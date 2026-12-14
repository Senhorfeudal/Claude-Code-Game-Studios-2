# External scan — top-down tactical/stealth shooter (Bullet Echo-like)

- Project kind: game
- Sector: top-down tactical shooter / stealth-lite (limited vision), small browser prototype
- Scanned: 2026-12-14 — engine/platform/stage: web target, no engine set, stage Concept (workflow minimal)
- Decision informed: which core mechanics and scope cuts make a small Bullet Echo-like browser prototype fun and feasible.

## Sources
| Source | URL | What it shows | Recency | Licence | Evidence strength |
| --- | --- | --- | --- | --- | --- |
| S1 ZeptoLab — Bullet Echo product page | https://www.zeptolab.com/games/bullet-echo | Limited vision ("you can hear enemies' steps and shots"), top-down PvP, short squad/solo modes, heroes with abilities | Live page | Proprietary product (mechanics studied only) | Medium |
| S2 Nicky Case — Sight & Light | https://ncase.me/sight-and-light/ | 2D visibility algorithm: rays to segment endpoints ± small angle, sort, visibility polygon | Undated tutorial, algorithmic | Not declared (study only) | High (technique) |
| S3 MDN — 2D collision detection | https://developer.mozilla.org/en-US/docs/Games/Techniques/2D_collision_detection | AABB and circle collision, broad/narrow phase | Modified 2026-05-04 | CC-licensed MDN content | High |
| S4 GitHub fog-of-war topic (JS) + alien-cosmic | https://github.com/topics/fog-of-war?l=javascript | Ecosystem: small browser games with fog of war exist; scope context | Fetched 2026-12-14 | Not assessed | Low-Medium |

Web search was unavailable in this runtime; evidence comes from direct fetches. Player-pain/failure-mode claims: NOT ASSESSED.

## What is different out there
- S1: the product identity is limited vision + inferring enemies by sound/steps; the whole mobile meta (heroes, modes, battle royale) is layered on top.
- S2: a concrete, reproducible 2D visibility-polygon technique fits the flashlight-cone hook cheaply.
- S3: simple circle/AABB collision is enough for a few entities in a canvas loop.
- S4: small no-build browser games with fog of war ship, but at much larger genre complexity than this target.

## Reapplication proposals
| Type | Proposal | Evidence | Confidence | Owner skill/agent | Status | Applied to |
| --- | --- | --- | --- | --- | --- | --- |
| IMPLEMENTATION | Build a "cone + contact" micro-loop first: 1 arena, 1 player, 2 bots, move/shoot/health/restart | S1 | High | /prototype | applied | design/game-brief.md |
| IMPLEMENTATION | Limited vision as the main hook, simple raycast visibility polygon | S1, S2 | High | /prototype + gameplay-programmer | applied | design/game-brief.md |
| IMPLEMENTATION | Replace audio footstep intel with cheap visual noise pings first | S1 | Medium | game-designer + gameplay-programmer | declined | deferred in brief Out of scope |
| IMPLEMENTATION | Cut mobile live-ops scope hard for v0 | S1 | Medium | creative-director + /prototype | applied | design/game-brief.md |

Verdict: sourced scan with Medium/Low gaps (no forum/postmortem evidence).
