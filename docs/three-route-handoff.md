# Three distinct routes

Kevin approved an exact-three success contract on December 19, 2026. A completed live plan must contain exactly three geographically distinct routes. If the bounded search finds fewer, return a failure and let the user change the endpoints.

## Backend work for Claude

Start from the latest origin/development in a dedicated worktree. Keep this change in its own PR. The current frontend comparison uses the existing response fields.

- Start with OSRM alternatives and search additional corridors using via-points when needed.
- Measure geometric overlap for every pair. The approved starting target is at least 25% distinct route distance for each alternative, with an explicitly documented spatial tolerance. Compare geometry independently of vertex density and direction.
- Reject candidates whose routing duration exceeds 140% of the fastest initial route. Reject duplicated routes, loops introduced to create differences, and candidates with displaced endpoints.
- Select a compatible set of three from the candidate pool. A greedy selection can miss a valid triple, so check candidate combinations.
- Bound candidate requests and total elapsed time. Respect upstream request limits and use caching. Fetch weather only after selecting the three geometries.
- Preserve existing risk classification, ranking and timing behavior on the selected routes.

## Proposed failure response

Use HTTP 422 with code `insufficient_distinct_routes` in the existing error envelope. Suggested message is `Three distinct routes could not be found. Try a different origin or destination.` Suggested details are `required_routes: 3` and `found_routes: N`. These fields describe the completed search, which cannot prove every possible road alternative was considered. Upstream failures keep their existing 502/504 codes.

The proposed error code needs confirmation in the backend handoff. Astra will connect it to the trip editor with preserved inputs and field-independent feedback. Successful responses preserve the existing route shape.

## Verification

Cover duplicate geometry with different vertex spacing, alternatives sharing the beginning and end, pairwise overlap boundaries, the 40% duration boundary, exactly three selected from four or more candidates, fewer than three after search exhaustion, invalid via-points, upstream outages, cache reuse and a failed search that makes no weather calls. Update existing API tests that currently require two routes. Preserve historical storm replay coverage using its recorded geometry at the appropriate service boundary.

## Other approved updates

Astra is implementing the route comparison interface first. Upcoming hazard information can use the existing checkpoint risk and ETA fields. Storm replay and animated weather layers require a separate contract discussion, particularly historical replay inputs and hourly wind direction. Kevin will approve production releases.
