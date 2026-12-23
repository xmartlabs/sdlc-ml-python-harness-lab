"""Vision transport uses a real bounded HTTP capture and a fake model server."""

import base64
import hashlib
import json
import struct
import threading
import time
import zlib
from contextlib import suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from harness_lab_app.gameplay.contracts import ControlBounds, Observation


@pytest.fixture
def observation():
    return Observation(
        episode_id="race-test",
        observation_id="a" * 64,
        tick=180,
        ticks_to_advance=12,
        tick_rate=60,
        instructions="SECRET_INSTRUCTIONS",
        state={"x": 123.456, "z": 987.654, "heading": 0.5, "hidden": "SECRET_STATE"},
        controls={"steer": ControlBounds(minimum=-1.0, maximum=1.0)},
        terminal=False,
    )


@pytest.fixture
def endpoints(observation):
    def chunk(kind, data):
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data))
        )

    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">II", 640, 360) + b"\x08\x02\0\0\0")
        + chunk(b"IDAT", zlib.compress(b"\0" * (360 * (1 + 640 * 3))))
        + chunk(b"IEND", b"")
    )
    metadata = {
        "observation_id": observation.observation_id,
        "tick": 180,
        "image_base64": base64.b64encode(png).decode(),
        "frame_sha256": hashlib.sha256(png).hexdigest(),
        "renderer_version": "race-vision.v1",
        "renderer_sha256": "b" * 64,
        "browser_version": "Chromium-test",
        "width": 640,
        "height": 360,
        "camera": "follow",
        "hud": False,
        "capture_seconds": 0.01,
    }
    requests = []
    status = {
        "model": 200,
        "vision": True,
        "instance_id": "loaded-1",
        "context_length": 4096,
        "quantization": "Q4",
        "loaded": True,
    }

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.path != "/health":
                time.sleep(status.get("discovery_delay", 0))
            if self.path == "/health":
                value = {
                    key: value
                    for key, value in metadata.items()
                    if key
                    not in (
                        "image_base64",
                        "observation_id",
                        "tick",
                        "frame_sha256",
                        "capture_seconds",
                    )
                }
            else:
                value = {
                    "models": [
                        {
                            "type": "llm",
                            "key": "test/model",
                            "capabilities": {"vision": status["vision"]},
                            "loaded_instances": [
                                {
                                    "id": status["instance_id"],
                                    "config": {
                                        "context_length": status["context_length"]
                                    },
                                }
                            ]
                            if status["loaded"]
                            else [],
                            "quantization": {"name": status["quantization"]},
                        }
                    ]
                }
            self.send_response(200)
            self.end_headers()
            with suppress(BrokenPipeError):
                self.wfile.write(json.dumps(value).encode())

        def do_POST(self):
            value = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append((self.path, value))
            if self.path == "/v1/frame":
                answer = metadata
                code = 200
            else:
                if status.get("before_model"):
                    status["before_model"]()
                code = status["model"]
                answer = {
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "version": "gameplay.v1",
                                        "observation_id": observation.observation_id,
                                        "controls": {"steer": 0.0},
                                    }
                                )
                            },
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 14, "completion_tokens": 8},
                }
            self.send_response(code)
            self.end_headers()
            self.wfile.write(json.dumps(answer).encode())

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", requests, metadata, status, png
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def policy_for(url, tmp_path):
    from harness_lab_app.gameplay.lmstudio import LMStudioPolicy
    from harness_lab_app.gameplay.vision import CaptureClient, VisionPolicy

    text = LMStudioPolicy.connect(url, "test/model")
    return VisionPolicy(text, CaptureClient(url), tmp_path)


@pytest.mark.parametrize(
    "invalid", [float("nan"), float("inf"), True, "10", {"nested": float("nan")}, [1]]
)
def test_vision_optional_provider_facts_cannot_prevent_finalization(
    tmp_path, monkeypatch, invalid
):
    from harness_lab_app.gameplay import vision
    from harness_lab_app.gameplay.contracts import EpisodeConfig
    from harness_lab_app.gameplay.fixture import LineWorld
    from harness_lab_app.gameplay.lmstudio import LMStudioPolicy
    from harness_lab_app.gameplay.runner import run_episode
    from harness_lab_app.local_tuning.servers import LMStudioServer

    directory = tmp_path / "episode"
    text = LMStudioPolicy(LMStudioServer("http://unused"), "frozen", "loaded", {}, {})
    policy = vision.VisionPolicy(text, vision.CaptureClient("http://unused"), directory)
    monkeypatch.setattr(policy, "_check_model_identity", lambda _timeout: None)

    def capture(observation, timeout):
        return vision.CapturedFrame(
            b"fake frame; capture transport tested separately",
            {
                "tick": observation.tick,
                "observation_id": observation.observation_id,
                "frame_sha256": "b" * 64,
            },
        )

    monkeypatch.setattr(policy.capture_client, "capture", capture)

    def request(url, timeout, body):
        observation_id = body["response_format"]["json_schema"]["schema"]["properties"][
            "observation_id"
        ]["const"]
        return {
            "model": invalid,
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {
                                "observation_id": observation_id,
                                "controls": {"move": 1.0},
                            }
                        )
                    },
                    "finish_reason": invalid,
                }
            ],
            "usage": {
                "prompt_tokens": invalid,
                "completion_tokens": 4,
                "completion_tokens_details": {"reasoning_tokens": 2},
            },
        }

    monkeypatch.setattr(vision, "get_json", request)
    replay = run_episode(
        LineWorld(),
        policy,
        EpisodeConfig(episode_id="vision-safe-facts", seed=7),
        directory,
    )
    assert replay.result.status == "completed"
    assert (directory / "replay.json").is_file()
    json.dumps(replay.model_dump(mode="json"), allow_nan=False)
    facts = replay.frames[0].provenance
    assert facts["prompt_tokens"] is None
    assert facts["completion_tokens"] == 4
    assert facts["reasoning_tokens"] == 2
    assert facts["frame_path"]
    assert (directory / facts["frame_path"]).is_file()


@pytest.mark.parametrize(
    "field,value",
    [
        ("instance_id", "replacement"),
        ("context_length", 8192),
        ("quantization", "Q8"),
        ("loaded", False),
    ],
)
def test_model_identity_drift_between_decisions_stops_before_capture(
    tmp_path, endpoints, observation, field, value
):
    from harness_lab_app.gameplay.contracts import DecisionFailure

    policy = policy_for(endpoints[0], tmp_path)
    policy(observation, 3)
    endpoints[3][field] = value
    next_observation = observation.model_copy(
        update={"observation_id": "d" * 64, "tick": 192}
    )
    endpoints[2].update(observation_id=next_observation.observation_id, tick=192)
    with pytest.raises(DecisionFailure) as error:
        policy(next_observation, 3)
    assert error.value.provenance["model_call"] is False
    assert error.value.provenance["failure_stage"] == "model_identity"
    assert len(endpoints[1]) == 2
    assert len(list((tmp_path / "frames").glob("*.png"))) == 1


def test_discovery_timeout_has_no_capture_or_provider_call(
    tmp_path, endpoints, observation
):
    from harness_lab_app.gameplay.contracts import DecisionFailure

    policy = policy_for(endpoints[0], tmp_path)
    endpoints[3]["discovery_delay"] = 0.1
    with pytest.raises(DecisionFailure) as error:
        policy(observation, 0.01)
    assert error.value.outcome == "timeout"
    assert error.value.provenance["failure_stage"] == "model_identity"
    assert error.value.provenance["model_call"] is False
    assert not endpoints[1]


def test_discovery_time_reduces_capture_and_inference_budget(
    tmp_path, endpoints, observation, monkeypatch
):
    from harness_lab_app.gameplay import vision

    policy = policy_for(endpoints[0], tmp_path)
    endpoints[3]["discovery_delay"] = 0.02
    capture = policy.capture_client.capture
    get_json = vision.get_json
    budgets = []

    def capture_with_budget(obs, timeout):
        budgets.append(timeout)
        return capture(obs, timeout)

    def request_with_budget(url, timeout, payload=None):
        budgets.append(timeout)
        return get_json(url, timeout, payload)

    monkeypatch.setattr(policy.capture_client, "capture", capture_with_budget)
    monkeypatch.setattr(vision, "get_json", request_with_budget)
    reply = policy(observation, 1)
    assert 0 < budgets[1] < budgets[0] < 0.99
    assert reply.provenance["identity_check_seconds"] >= 0.02


def test_image_request_excludes_hidden_state_and_archives_before_model(
    tmp_path, endpoints, observation
):
    url, requests, _, _, png = endpoints
    policy = policy_for(url, tmp_path)
    reply = policy(observation, 3)
    capture, model = requests
    assert capture == (
        "/v1/frame",
        {
            "observation_id": observation.observation_id,
            "tick": 180,
            "pose": {"x": 123.456, "z": 987.654, "heading": 0.5},
        },
    )
    serialized = json.dumps(model[1])
    for secret in (
        "SECRET_STATE",
        "SECRET_INSTRUCTIONS",
        "123.456",
        "987.654",
        "heading",
    ):
        assert secret not in serialized
    assert model[1]["model"] == "loaded-1"
    content = model[1]["messages"][0]["content"]
    assert (
        content[1]["image_url"]["url"]
        == "data:image/png;base64," + base64.b64encode(png).decode()
    )
    assert model[1]["response_format"]["json_schema"]["strict"] is True
    assert (tmp_path / reply.provenance["frame_path"]).read_bytes() == png
    assert reply.provenance["inference_seconds"] >= 0
    assert reply.provenance["capture_seconds"] >= 0
    assert len(reply.provenance["request_sha256"]) == 64
    assert len((tmp_path / "vision.jsonl").read_text().splitlines()) == 1


@pytest.mark.parametrize(
    "field,value",
    [
        ("frame_sha256", "c" * 64),
        ("width", 1),
        ("image_base64", "garbage"),
        ("observation_id", "wrong"),
        ("hud", True),
        ("camera", "overview"),
    ],
)
def test_capture_rejects_invalid_or_stale_frames(endpoints, observation, field, value):
    from harness_lab_app.gameplay.vision import CaptureClient

    url, requests, metadata, _, _ = endpoints
    metadata[field] = value
    with pytest.raises(ValueError):
        CaptureClient(url).capture(observation, 3)
    assert len(requests) == 1


def test_provider_error_preserves_frame_evidence_without_retry(
    tmp_path, endpoints, observation
):
    from harness_lab_app.gameplay.contracts import DecisionFailure

    url, requests, _, status, _ = endpoints
    status["model"] = 400
    with pytest.raises(DecisionFailure) as error:
        policy_for(url, tmp_path)(observation, 3)
    assert error.value.provenance["failure_stage"] == "inference"
    assert (tmp_path / error.value.provenance["frame_path"]).is_file()
    assert len(requests) == 2


def test_capture_timeout_prevents_model_call(
    tmp_path, endpoints, observation, monkeypatch
):
    from harness_lab_app.gameplay.contracts import DecisionFailure

    policy = policy_for(endpoints[0], tmp_path)

    def timeout(*args):
        raise TimeoutError("secret service details")

    monkeypatch.setattr(policy.capture_client, "capture", timeout)
    with pytest.raises(DecisionFailure) as error:
        policy(observation, 3)
    assert error.value.outcome == "timeout"
    assert error.value.provenance["failure_stage"] == "capture"
    assert endpoints[1] == []


def test_preflight_checks_capability_and_records_renderer_contract(tmp_path, endpoints):
    policy = policy_for(endpoints[0], tmp_path)
    policy.preflight()
    assert policy.provenance["renderer_sha256"] == "b" * 64
    endpoints[3]["vision"] = False
    with pytest.raises(ValueError, match="vision"):
        policy.preflight()
    assert endpoints[1] == []
    assert not list(tmp_path.iterdir())


def test_renderer_drift_fails_before_model(tmp_path, endpoints, observation):
    from harness_lab_app.gameplay.contracts import DecisionFailure

    policy = policy_for(endpoints[0], tmp_path)
    policy.preflight()
    endpoints[2]["renderer_sha256"] = "c" * 64
    with pytest.raises(DecisionFailure) as error:
        policy(observation, 3)
    assert error.value.provenance["failure_stage"] == "capture"
    assert error.value.provenance["model_call"] is False
    assert len(endpoints[1]) == 1


def test_capture_json_response_is_bounded(endpoints, observation):
    from harness_lab_app.gameplay.vision import CaptureClient

    endpoints[2]["image_base64"] = "a" * 1500001
    with pytest.raises(ValueError, match="exceeds"):
        CaptureClient(endpoints[0]).capture(observation, 3)


def test_short_capture_budget_never_calls_provider(
    tmp_path, endpoints, observation, monkeypatch
):
    import time

    from harness_lab_app.gameplay.contracts import DecisionFailure

    policy = policy_for(endpoints[0], tmp_path)
    capture = policy.capture_client.capture
    # The capture is a real request inside the budget, so the budget has to be
    # roomy: with 5 ms a busy machine timed out before the request went out.
    budget = 1.0

    def delayed(*args):
        result = capture(*args)
        time.sleep(budget)
        return result

    monkeypatch.setattr(policy.capture_client, "capture", delayed)
    with pytest.raises(DecisionFailure) as error:
        policy(observation, budget)
    assert error.value.outcome == "timeout"
    assert error.value.provenance["model_call"] is False
    assert len(endpoints[1]) == 1


def test_frame_evidence_exists_when_provider_receives_request(
    tmp_path, endpoints, observation
):
    def check():
        assert list((tmp_path / "frames").glob("*.png"))
        assert (tmp_path / "vision.jsonl").read_text()

    endpoints[3]["before_model"] = check
    policy_for(endpoints[0], tmp_path)(observation, 3)


def test_model_timeout_keeps_saved_frame_and_separate_timing(
    tmp_path, endpoints, observation, monkeypatch
):
    from harness_lab_app.gameplay import vision
    from harness_lab_app.gameplay.contracts import DecisionFailure

    def timeout(*args):
        raise TimeoutError("secret provider detail")

    monkeypatch.setattr(vision, "get_json", timeout)
    with pytest.raises(DecisionFailure) as error:
        policy_for(endpoints[0], tmp_path)(observation, 3)
    evidence = error.value.provenance
    assert error.value.outcome == "timeout"
    assert evidence["model_call"] is True
    assert evidence["capture_seconds"] >= 0
    assert evidence["inference_seconds"] >= 0
    assert (tmp_path / evidence["frame_path"]).is_file()
    assert "secret" not in str(error.value)
