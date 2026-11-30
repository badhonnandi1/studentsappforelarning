-- One board (07 §C.3 boards/apply.lua; 01 R20). KEYS[1] the board, KEYS[2] its marker: a sorted
-- set of the ledger positions applied in the last window (member position, score microseconds).
-- ARGV[1] EXPIREAT second (0: none), ARGV[2] window in microseconds, then quadruples
-- (position, microseconds, member, amount). An entry is applied once: when it is newer than the
-- highest applied minus the window and not already in the marker. ZINCRBY and the marker change
-- in one atomic step, so a retry or an out-of-order batch inside the window counts once.
-- Returns {applied, fresh (1 when the marker did not exist: a new board or a Redis loss)}.
local fresh = 1 - redis.call('EXISTS', KEYS[2])
local top = redis.call('ZRANGE', KEYS[2], -1, -1, 'WITHSCORES')
local high = 0
if top[2] then high = tonumber(top[2]) end
local window = tonumber(ARGV[2])
local applied = 0
for i = 3, #ARGV, 4 do
  local at = tonumber(ARGV[i + 1])
  if at > high - window and not redis.call('ZSCORE', KEYS[2], ARGV[i]) then
    redis.call('ZINCRBY', KEYS[1], ARGV[i + 3], ARGV[i + 2])
    redis.call('ZADD', KEYS[2], at, ARGV[i])
    if at > high then high = at end
    applied = applied + 1
  end
end
if applied > 0 then
  redis.call('ZREMRANGEBYSCORE', KEYS[2], '-inf', '(' .. string.format('%.0f', high - window))
  if ARGV[1] ~= '0' then
    redis.call('EXPIREAT', KEYS[1], ARGV[1])
    redis.call('EXPIREAT', KEYS[2], ARGV[1])
  end
end
return {applied, fresh}
