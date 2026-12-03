-- One vote per player, game, emulator and build: a new vote replaces it.
CREATE TABLE IF NOT EXISTS votes (
  voter TEXT NOT NULL,          -- hash of the random id of an NX2 Launcher install
  game TEXT NOT NULL,           -- program id, or the folded name when there is none
  name TEXT NOT NULL,
  fork TEXT NOT NULL,
  build TEXT NOT NULL,
  gpu TEXT NOT NULL,            -- card maker only
  os TEXT NOT NULL,
  result INTEGER NOT NULL,      -- 0 good, 1 mid, 2 bad
  day TEXT NOT NULL,
  PRIMARY KEY (voter, game, fork, build)
);
CREATE INDEX IF NOT EXISTS votes_day ON votes(day);
-- Writes per address and per day, against floods. The address is never kept: only its hash, salted with a
-- random value of the day that is deleted with it.
CREATE TABLE IF NOT EXISTS hits (k TEXT PRIMARY KEY, n INTEGER NOT NULL, day TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS salt (day TEXT PRIMARY KEY, v TEXT NOT NULL);
