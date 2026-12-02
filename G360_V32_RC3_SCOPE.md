# Guardian 360 V3.2 RC3 — Premium Experience

Parent: 7139a9d2c1c87ca2716fca5e09fa97a0049d8c32. Preserve all RC2 algorithms; only runtime identity changes on backend. Existing font stacks retained. Light/Dark/System stored locally; dual core tabs reuse same report; evidence graph displays only existing edge observations. Initial wallet brief explicitly applies to all scanned networks. No new RPC calls.

## Independent deployment

V3.1 remains at its existing URL, main, tag and Render service. Do NOT merge this branch to main or apply the existing render.yaml blueprint. That blueprint is historical V3.1 configuration. Create an independently approved V3.2 service from the reviewed candidate commit, root backend, public API only, auto-deploy off, explicit environment configuration and bounded API quota. Existing frontend configuration is deliberately unbound; no requests to a guessed host. Only after confirming ownership of the new service and matching its health pin and read-only flags, generate a separate static deployment artifact by binding config.js to the approved HTTPS origin, preserving every other byte, and record its SHA-256. Publish to a separate static hosting target (for example a dedicated Pages publication repository), not the existing V3.1 Pages workflow. No production mutation or costs authorised by this package. Rollback V3.2 by withdrawing the separate publication or redeploying its prior verified artifact; V3.1 is unchanged.

## V3.3

Future integration of V3.1 wallet strengths with V3.2 Contract X-Ray and premium experience. V3.2 already inherits V3.1 source, so use reviewed capabilities rather than blindly merging old code or combining runtime pins. No V3.3 work in this candidate.

## Open gates

Real device, user comprehension, full accessibility, actual separate hosting configuration, dependency build and production acceptance. No general safety certification, exhaustive inventory, or effective authority claim.
