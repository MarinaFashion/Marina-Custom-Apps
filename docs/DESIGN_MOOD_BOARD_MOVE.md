# Controlled Design Code Mood Board move

Use **Actions → Move to Mood Board** on a saved Design Code. The actor needs the **Move Design to Mood Board** action, read and write on every affected Design Code, and read on both boards. Existing ordinary edits to the board link remain blocked.

A move keeps the Design Code identifier, team snapshot, milestone plans, execution and custody records, categories, costs, and items intact. The destination must match the design's Year and Season. Its Collection is adopted; Drop and Display Date are preserved. Later board edits do not overwrite the moved design's saved planning fields. A reciprocal Upper/Bottom set moves in one transaction with an audit comment on both partners. The report layout and calculations are unchanged.

The original Tech Pack board stays attached to the design as evidence scope, including for future publications matching that original board and designer. Documents and existing file assignments are not rewritten. Existing Cost Breakdowns still block the move until their reporting behavior has been tested separately. The move never unlinks a partner or assigns the destination Team Pool. Board visibility still follows existing permission rules.

## Demo gate before Main

1. Deploy and migrate the branch on isolated Demo. Grant only the new action to the real test actor and verify source/destination board read and both Design Code write checks.
2. On the restored Demo copy, move the K039P design from Soft Architecture (Hajj) to Summer Textures (Summer). Confirm Collection becomes Summer without changing Drop or Display Date. Verify exact original team, owners, plan/execution/custody identifiers, and existing or pending Tech Pack evidence for the design's original board and designer. Advance the next step under its original assignee.
3. Move a valid Tech Pack-exempt linked pair; confirm both move, remain linked, and count once as a Set. Deny write access to one partner and verify that neither moves.
4. Try stale design data, a destination in a different season, a Tech Pack from the destination rather than the original board, and an existing Cost Breakdown. Verify inappropriate moves/evidence are rejected and existing records remain intact.
5. Edit the destination board on Demo after a successful move. Verify moved designs retain their planning values (including after a normal Design Code save) and ordinary designs continue to inherit board changes. Verify normal actor board visibility and existing design/related-document access.
6. Check audit comments and verify no change to the Overview template. Do not promote before these checks pass.
