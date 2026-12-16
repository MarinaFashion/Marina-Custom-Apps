# Controlled Design Code Mood Board move

Use **Actions → Move to Mood Board** on a saved Design Code. The actor needs the **Move Design to Mood Board** action, read and write on every affected Design Code, and read on both boards. Existing ordinary edits to the board link remain blocked.

A move keeps the Design Code identifier, team snapshot, milestone plans, execution and custody records, categories, costs, and items intact. The destination must match the design's current Year, Season, Collection, Drop and Display Date. Later board edits do not overwrite the moved design's saved planning fields. A reciprocal Upper/Bottom set moves in one transaction with an audit comment on both partners. The report layout and calculations are unchanged.

This release deliberately rejects designs that rely on a board-scoped Tech Pack (including an active Tech Pack workflow with a designer), a linked board-scoped Tech Pack assignment, and designs with Cost Breakdowns. It never rewrites historical evidence or costs, unlinks a partner, or assigns the destination Team Pool. Board visibility still follows existing permission rules.

## Demo gate before Main

1. Deploy and migrate the branch on isolated Demo. Grant only the new action to the real test actor and verify source/destination board read and both Design Code write checks.
2. On two boards with matching planning fields, move a Tech Pack-exempt standalone design with an active milestone. Verify exact original team, owners, plan/execution/custody identifiers, and linked ERP Item before and after. Advance the next step under its original assignee.
3. Move a valid Tech Pack-exempt linked pair; confirm both move, remain linked, and count once as a Set. Deny write access to one partner and verify that neither moves.
4. Try stale design data, a destination with a different display date, an existing board-scoped Tech Pack assignment, an active Tech Pack dependency, and an existing Cost Breakdown. Verify all rejection cases leave the Design Codes and their history unchanged.
5. Edit the destination board on Demo after a successful move. Verify moved designs retain their planning values (including after a normal Design Code save) and ordinary designs continue to inherit board changes. Verify normal actor board visibility and existing design/related-document access.
6. Check audit comments and verify no change to the Overview template. Do not promote before these checks pass.
