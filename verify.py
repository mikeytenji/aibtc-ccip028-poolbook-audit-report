# Exact integer checks for ccip028 pool-book audit @474ef66. No chain access.
# F1: bare set-paused false lifts freeze (ccd015 L189-198, is-frozen L548-552)
FREEZE, NOTICE = 144, 288
closes, height = 10000, 9900
frozen_before = height + FREEZE >= closes
closes2 = max(closes, height + NOTICE)          # set-paused false, was NOT paused
frozen_after = height + FREEZE >= closes2
print("F1 frozen before/after bare unpause:", frozen_before, frozen_after, "closes", closes, "->", closes2)
assert frozen_before and not frozen_after and closes2 == 10188
# repeat every 143 blocks: close keeps moving, freeze never re-enters
h, c = height, closes2
for _ in range(10):
    h += 143; c = max(c, h + NOTICE)
    assert h + FREEZE < c
print("F1 repeated bare unpause: close pushed to", c, "at height", h, "- freeze never re-enters")

# F2: 1-uMIA dust position locks pool-dues crumbs (withdraw L308-323, claim-for L381-395,
# get-sellable-mia L694-698, leave-pool L893-914)
MIN_POOL_MIA = 1_000_000
dues = {"sellers": 0, "owed": 5_100_000}        # state from prior zero-seller finding (credited)
deposit, withdraw = 100_000_000_000, 99_999_999_999   # 100k MIA in, all but 1 uMIA out
pos_mia = deposit - withdraw
dues["sellers"] = 1                              # join on deposit; withdraw partial: no leave
sellable = pos_mia if pos_mia >= MIN_POOL_MIA else 0
print("F2 position mia:", pos_mia, "sellable:", sellable, "dues:", dues)
assert pos_mia == 1 and sellable == 0 and dues == {"sellers": 1, "owed": 5_100_000}
# claim-for pays 0, rewrites amount=1 same pool -> no leave-pool; clear fills 0. Crumbs locked.

# Extension (credited family): gain-of floors scale as amount/p0, claim-for crystallizes S_next remainder
# amount=10M MIA, p0 just above SCALE_FACTOR, pool49 price 104142, two fills ustx=9,997,632
amount, p0 = 10**13, 1_000_000_001
S_old, S_next = 999, 999_763_200_999
gain = amount * (S_old + S_next // 10**9) // p0
exact = 2 * 9_997_632
print("EXT gain:", gain, "exact proceeds:", exact, "lost uSTX:", exact - gain)
assert gain == 19_979_999 and exact - gain == 15_265
print("ALL CHECKS PASS")
