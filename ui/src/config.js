// Configuration
// CP4: pointed at the real engine (engine/server.py on :8000).
// To replay against the canned fake stream, run `shared/fake_stream.py`
// on the same port; the event envelope is identical.
export const BASE_URL = 'http://localhost:8000'

// Default brief for demo
export const DEFAULT_BRIEF = {
  product: 'Cold brew concentrate, 12-pack',
  objective: 'Back-to-school launch',
  totalBudget: 180000,
  durationWeeks: 6,
  proposedChannels: [
    { name: 'Meta', budget: 80000 },
    { name: 'TikTok', budget: 30000 },
    { name: 'Walmart Connect', budget: 40000 },
    { name: 'Google', budget: 30000 },
  ],
}
