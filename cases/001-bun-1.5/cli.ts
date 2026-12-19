type Entry = { id: number; score: number };
const buckets: Entry[] = [];
let checksum = 0;
for (let i = 0; i < 50_000; i++) {
  const slot = i & 255;
  const prev = buckets[slot]?.score ?? 0;
  const entry = { id: i, score: (prev + (i * 17) % 1009) % 65521 };
  buckets[slot] = entry;
  checksum = (checksum + entry.score + entry.id % 13) >>> 0;
}
console.log(checksum);
