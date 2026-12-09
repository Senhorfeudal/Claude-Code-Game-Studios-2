# Spec Test Result: /story-done

Date: 2026-12-09
Spec: studio-tests/skills/readiness/story-done.md
Skill: .claude/skills/story-done/SKILL.md (+ references/)

## Static Assertions

- [PASS] Required frontmatter fields present
- [PASS] >=5 phase headings (Phases 1-8)
- [PASS] Verdict keywords COMPLETE / COMPLETE WITH NOTES / NOT ASSESSED / BLOCKED
- [PASS] Write/Edit in allowed-tools with ask-before-write language
- [PASS] Next-step handoff (Phase 8)

## Cases

| Case | Verdict |
|---|---|
| 1. Happy path, criteria covered | PASS (after the Code Review line) |
| 2. Manual or playtest verification | PASS (after the Phase 7 entry fix) |
| 3. GDD deviation -> BLOCKED | PASS (after the Phase 7 entry and Deviations fixes) |
| 4. No argument, auto-detect | PASS |
| 5. LP-CODE-REVIEW across review modes | PASS (via references/review-gates.md) |
| 6. UI story at minimal, no sprint plan | PASS |
| 7. NOT ASSESSED, unevaluable criterion | PASS (after the Phase 7 entry fix) |
| 8. References read only on the needed branch | PASS |

## Protocol Compliance

- [PASS] References read only on the branch that needs them
- [PASS] Asks via AskUserQuestion before updating the story file
- [PASS] Tech-debt register only when picked, as register rows
- [PASS] Presents the complete report before asking
- [PASS] Ends by surfacing the next story
- [PASS] Never closes a BLOCKED or NOT ASSESSED story on its own
- [PASS] Never skips code review silently

## Overall Verdict: PASS
