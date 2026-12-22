const query = (runIds: string[]) => new URLSearchParams(runIds.map((id) => ["run_id", id])).toString();

/** The Share page for these runs, in this order (ADR-0124). */
export const sharePath = (runIds: string[]) => `/advanced/compare/share?${query(runIds)}`;

/** The Compare page with these runs already picked. */
export const comparePath = (runIds: string[]) => `/advanced/compare?${query(runIds)}`;
