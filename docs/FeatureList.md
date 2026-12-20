&#x20;MUST (demo does not exist without these)



1\. Snapshot-driven train status feed

&#x20;   - A JSON file with 3 to 4 snapshots of Train 1 (delay 47 min, then 70 min, with "last updated" times).

&#x20;   - A "Simulate new update" button loads the next snapshot.

&#x20;   - Why: every other feature reads from this. Build it first.

2\. Connection Risk + Uncertainty Engine

&#x20;   - Input: ETA, delay, data age, transfer time, boarding cutoff.

&#x20;   - Output: an ETA range (not one number) and a risk percentage.

&#x20;   - Rule-based math is fine. Stale data must widen the range.

&#x20;   - Why: this is your core idea and your answer to the hard problem.

3\. Recovery Agent with a feasibility check

&#x20;   - Stage 1: can the passenger still reach Kanpur in time? Stage 2: find a new journey.

&#x20;   - Reads from small hardcoded tables of trains, buses, and cab prices.

&#x20;   - Rejects options the passenger cannot actually reach (wrong pickup point, missed boarding cutoff).

&#x20;   - Why: this is what separates you from a simple route search.

4\. Fog band UI with live re-rank

&#x20;   - The wide ETA band on a timeline, the risk meter, and 3 ranked option cards.

&#x20;   - When a new snapshot loads, the band and meter change and the top card re-ranks, with a "Plan changed" banner.

&#x20;   - Why: this is your wow moment. It must be on screen.

5\. Agent trace panel + AWS runtime

&#x20;   - A visible step-by-step list of what each agent did.

&#x20;   - Run the agents on the AWS service the hackathon expects (check the rules page, likely Bedrock).

&#x20;   - Why: judges score the agent behavior and the AWS use.



&#x20;SHOULD (only if MUST is done and tested)



1\. Passenger preference toggle (Cheapest / Fastest). It changes the ranking live. Cheap to build, and it shows the decision layer.

2\. Plain-language explanation on each card. One sentence of reasoning, e.g. "Bus is cheaper but you must leave the train at Tundla by 13:15."

3\. Passenger approval screen. The "Approve option" button leads to a simple confirmation page. It closes the story and takes about an hour.



&#x20;NEVER (explicitly out)



\- Real NTES scraping or browser automation. It will break and may break their terms.

\- Real booking or payment for bus, cab, or train.

\- User accounts, login, or saved profiles.

\- Multiple routes. One route only.

\- Real GPS or location permissions. Use a dropdown.

\- Real Google Maps routing. Hardcode distances.

\- Walking-speed profiles, station layout modeling, or a platform-change predictor beyond one flag in a table.

\- Historical delay analysis or ML training. You have no data, and fake ML will be exposed in Q\&A.

\- A mobile app, notifications, or SMS.

\- Any extra "agent" you cannot show doing something visible on screen.



&#x20;One rule for the clock



If a feature does not make the fog band, the re-rank, or the feasibility rejection look better, it is a SHOULD at best. Cut it first when time runs short.

