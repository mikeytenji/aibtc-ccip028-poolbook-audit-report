# Audit CCIP-028 pool book (PR #15) — ccd015 + activation

Commit tested: `474ef667aeb2ae07df11f296c8803cbfd0d5c6d059b050a30f84b988dd5e3085`
(PR #15 head, the commit the bounty names). Scope read first:
`SPEC-ccd015-pool-book.md`, then the whole
`contracts/extensions/ccd015-redemption-book-mia-stx.clar` (1,065 lines) and
`contracts/proposals/ccip028-activate-mia-fair-redemption.clar`.
Evidence: exact integer model transcribed from the Clarity (`verify.py` in
this repo, all checks pass) plus fuzzing of the clearing/accounting model
(below). No on-chain transactions.

## Dedup — prior findings credited, not re-claimed

All 13 prior submissions were read before filing. Already reported by others
(first reporter wins; credited here, not claimed): P degrading below
SCALE_FACTOR so a fresh seller is filled for 0 STX; zero-price pools filled
by `fill-step` so `clear` overspends the budget at par-scaled=1; a position
snapshotted at p0 < 1e9 forfeiting real MIA on the second rescale;
`pay-devs` reverting forever at dev-held=1; the off-chain bot pause deadlock;
MAX_PER_TRANSACTION per-call instead of cumulative; S-precision floor at
P=1e9 eating up to 9,999 uSTX; pool-dues with sellers=0 locking STX;
S[scale+2] unclaimable by old positions. Nothing in the bounty's not-paid
list is re-claimed. The three findings below are distinct from all of those.

## F1 (Low, privileged): a bare `set-paused false` lifts the freeze and delays the close — repeatedly, without ever pausing

`ccd015…clar:189-198` (`set-paused`):

```clarity
(var-set paused pause)
(and (not pause) (> (var-get epoch) u0)
  (var-set closes-at
    (max-of (var-get closes-at) (+ burn-block-height UNPAUSE_NOTICE))))
```

The close extension requires only `pause=false` and `epoch>0`. It never
checks that the book was actually paused. The spec says "**an unpause**
moves the close" — a transition, not an idempotent call.

Exact trace (`verify.py`): `closes-at=10000`, burn height 9900, `paused=false`.
Frozen: `9900+144 >= 10000` (`is-frozen`, L548-552), so `withdraw` and
move-to-a-pricier-pool revert `u15031`. One `set-paused false` call sets
`closes-at = max(10000, 9900+288) = 10188`; now `9900+144 < 10188`, the freeze
is lifted, withdrawals and pricier moves reopen until height 10044, and the
clear is delayed to 10188. Repeated every ≤143 blocks, the epoch never
closes and the freeze never re-enters — the freeze commitment ("what is in
the pools when the freeze starts is committed to the auction") is cancelled
without `paused` ever being observable as true.

Severity is honestly Low: only the DAO or an extension can call it, the
activated vault has no call path into the book, and the DAO could achieve the
same via a pause+unpause proposal. The real risk is a future defensive
proposal that ends with `set-paused false` (the activation proposal itself
does this at `ccip028-activate…clar:58`, safe there only because the close
was just set +1008 and par was 0) silently lifting a live freeze and delaying
the clear.

Fix: capture the old state and extend only on the paused→unpaused transition:

```clarity
(let ((was-paused (var-get paused)))
  (try! (is-dao-or-extension))
  (var-set paused pause)
  (and was-paused (not pause) (> (var-get epoch) u0)
    (var-set closes-at
      (max-of (var-get closes-at) (+ burn-block-height UNPAUSE_NOTICE)))))
```

## F2 (Low; Medium conditional on large crumbs): a 1-uMIA dust position permanently locks pool-dues crumbs and closes the recovery path

Locations: `withdraw` L308-323 (no minimum remainder),
`claim-for` L381-395 (rewrites the position whenever `mia>0`),
`get-sellable-mia` L694-698 (pool under `MIN_POOL_MIA=1,000,000` uMIA is
skipped by clear), `write-position` L819-856 (`leave-pool` only on pool
change or amount=0), `leave-pool` L893-914 (crumbs return to the budget only
when the last seller leaves).

The prior sellers=0 pool-dues lock (credited above) is recoverable by
anyone: deposit into that pool, then leave, and the crumbs return. A dust
position removes that recovery. Exact trace (`verify.py`): start from
pool 0 `pool-dues={sellers:0, owed:5,100,000 uSTX}`. Attacker deposits
100,000 MIA (meets the default min-deposit) into pool 0, then withdraws all
but 1 uMIA. State: position `mia=1`, `pool-dues={sellers:1, owed:5,100,000}`,
pool MIA `1 < MIN_POOL_MIA` so every `clear` fills 0 from it, and
`claim-for(attacker)` pays 0 and rewrites amount=1 in the same pool — no
`leave-pool`, ever. There is no permissionless way to evict the dust
position. Recovery needs a third party to deposit into that exact pool *and*
the budget to reach it with fill>0 (then `claim-for` can delete the dust
position), and the attacker can re-dust after the clear before `claim-for`
runs. In an expensive pool the budget never reaches, the lock is permanent.
Attacker cost: 1 uMIA locked plus gas (the 100k MIA is only temporary).

Honest severity: normal crumbs are rounding dust, so Low. It becomes Medium
only when large crumbs already exist via the credited findings (unowned MIA
bought into a seller-less pool, forfeited gains becoming crumbs) — this is
the permanency/amplification mechanism, not a new root cause, and the
creation of large crumbs is credited to the prior reporters.

Fix: (a) in `fill-step`/`clear`, do not credit `add-pool-owed`/`spent` for a
pool with `sellers=0` (the STX stays in the budget), so large crumbs never
form; and/or (b) let `claim-for` close a position with
`compounded < MIN_POOL_MIA`, returning its MIA+STX to the owner and running
`leave-pool`, so dust cannot block crumbs forever.

## F3 (Low, DAO-only): `set-min-deposit` has no upper bound

`set-min-deposit` L229-233 asserts only `amount>0`. If the DAO sets
`min-deposit = MAX_PER_TRANSACTION+1 = 10,000,000,000,001` uMIA, no new
seller can ever deposit: `deposit` L279 caps `amount<=10,000,000,000,000`
and L287 requires `total>=min-deposit`, and a new seller's total is just
`amount`. Existing holders with a large held balance can still top up. The
DAO can repair it by lowering the setting, so this is a configuration
footgun, not an attack. Fix: assert `amount<=MAX_PER_TRANSACTION` in
`set-min-deposit`.

## Extension of a credited family (not a new claim)

The S-precision loss already reported at P=1e9 is not capped near 10k uSTX:
each floor in `gain-of` (L771-785) — the S increment and the
`S[scale+1]/SCALE_FACTOR` term — is worth up to `amount/p0` uSTX. Exact
example (`verify.py`): 10M MIA position, `p0=1,000,000,001` (just *above*
SCALE_FACTOR, so outside the P-degradation report), pool 49, two fills of
9,997,632 uSTX each: gain on claim after the second fill is 19,979,999 uSTX
vs exact proceeds 19,995,264 — 15,265 uSTX lost. Permissionless `claim-for`
(including the spec's own claim bot) crystallizes the `S[scale+1]` remainder
permanently via the snapshot rewrite; a seller left alone could recover it
when `S[scale+1]` crosses the next multiple of 1e9. Credited to the prior
reporters of the rounding family; only the scale (`amount/p0`) and the
forced-crystallization trigger are added here.

## Checked clean (outside the credited findings and the not-paid list)

Model: exact integer transcription of find-step/fill-step/apply-fill/
compounded/gain-of/settle/write-position/pool-dues.

- 12,000 random sequences (6 seeds × 2,000; deposit/withdraw/move/claim/
  clear/fuel/recall/par-change; par 1..1e8): invariants held every op —
  sum(compounded) ≤ pool MIA, sum(gain) ≤ pool-dues owed,
  owed-ustx = sum(pool-dues), balance ≥ owed, sellers count = live
  positions, MIA/STX conservation, contract MIA = sum(pool MIA)+dev-held.
  0 violations outside the credited zero-price overspend runs.
- 20,000 pure find/fill cases: overspend occurred 247 times, **every** time
  with a zero-price pool filled (the credited finding); no overspend
  without a zero-price pool. Marginal fill always `fill<q`; cap/acquired
  consistent; MIN_POOL_MIA cannot split the two walks.
- Overflow: largest products `p*factor ≤ 1e36`, compounded/factor ≤ ~5e34 at
  full supply, `budget*PAR_SCALE ≤ 2e23` — all far under 2^128. p0 never 0;
  no underflow in compounded/gain-of/settle scale or S differences.
- Clearing/epoch: early/double clear blocked (`closes-at` resets +1008 from
  the clear block); budget-0 clear succeeds so the freeze always ends;
  burn never exceeds the MIA balance (`acquired ≤ sum(pool MIA)`).
- Freeze/pause: pricier move and withdraw blocked in freeze; deposit and
  cheaper move in freeze cannot pay anyone below their ask (uniform price);
  withdraw/claim stay open while paused (no pause trap for sellers);
  unpause-notice correct for a genuine transition, including pause before
  epoch 1 (F1 is only the bare-call case).
- Claim/claim-for/claim-many: STX only to the owner; snapshot rewrite
  prevents double-pay; duplicates and position-less owners in claim-many
  are safe.
- Deposit/settle ordering: settle runs before pool/min/transfer checks but
  every failure reverts atomically; top-up same pool and deposit to another
  pool at mia=0 leave/join pool-dues correctly; min-deposit never traps an
  existing position (move/withdraw/claim ignore it).
- pool-dues sellers count: no drift found across deposit/withdraw/move/
  claim/delete paths (F2 is a stuck count of 1, not a drift).
- dao-recall-stx: takes `balance − owed` only, never sellers' unclaimed
  STX. Fuel before clear counts, after clear it is next epoch's budget.
- update-par: only the first call opens epoch 1; refresh never moves the
  close; par 0/tiny fails cleanly without opening an epoch.
- Dev pay: `to-dev=min(acquired, 20M−dev-total)`, cap exact, no
  double-count; split half/rest correct; staged pay-devs after vest works;
  MIA balance always covers dev-held (dev-held=1 trap credited above).
- Activation: fully atomic (`try!` chain — a par failure rolls back the
  extension enable, ccd013 disable and allowlist); par≠0 guard prevents
  re-initialization; no half-activated state. Only weakness is the DAO
  pre-initializing par itself, which is the same approver power.

No seller can be paid twice or above par, and no non-privileged theft or
permanent lock beyond F2's conditional crumbs lock was found.
