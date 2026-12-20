Job: compute slack, then the probability of missing.



Step 1: slack

python

transfer\_needed = min\_transfer\_minutes + extra\_walk\_if\_platform\_changed

boarding\_closes = expected\_departure - boarding\_cutoff\_minutes



slack = (boarding\_closes - expected\_arrival) - transfer\_needed   # in minutes



Check against your example: the departure is 13:00 and the cutoff is 5 minutes, so boarding closes at 12:55. The arrival is 13:15 and the transfer is 30 minutes, so you are ready at 13:45.

slack = -50. That is already a miss on paper.



Check this: does min\_transfer\_minutes already include walking time? If yes, don't add the cutoff on top. Decide once and document it. This ambiguity is a classic source of off-by-5-minute bugs.



Step 2: probability



Treat slack as a bell curve (normal distribution) around the computed value:



python

from statistics import NormalDist



sigma\_total = math.sqrt(sigma\_late\*\*2 + departing\_sigma\*\*2)

p\_miss = NormalDist(mu=slack, sigma=sigma\_total).cdf(0)   # P(slack < 0)



Your example: slack = -50, sigma ≈ 44, so p\_miss ≈ 0.87.



Use sigma\_late when slack is above 0 (the risk is the train running later), and sigma\_early when slack is below 0 (the hope is the train catching up). A single branch keeps this simple.



Step 3: special cases (check before the math)

Case	risk\_level

can\_compute = false	UNKNOWN

Departing train cancelled	BROKEN (skip the math)

Arrival is actual and now > boarding closes	MISSED

Arrival is actual and slack ≥ 0	SAFE

Step 4: bands and urgency



Bands from p\_miss: SAFE (<0.10), WATCH (0.10–0.35), AT\_RISK (0.35–0.70), LIKELY\_MISS (>0.70).



Urgency combines risk and confidence. Missing a train costs more than preparing for one, so the rules lean toward acting early:



Risk	Confidence HIGH/MEDIUM	Confidence LOW

SAFE	NONE	WATCH

WATCH	WATCH	PREPARE

AT\_RISK	PREPARE	PREPARE

LIKELY\_MISS	ACT\_NOW	PREPARE



Why LOW confidence gives PREPARE, not ACT\_NOW: committing to a cab or bus on bad data wastes money. Preparing options is cheap and reversible.



Also compute minutes\_until\_boarding\_closes. Recovery needs it to know how much time is left.



Output

json

"risk": {

&#x20; "risk\_level": "LIKELY\_MISS",

&#x20; "p\_miss": 0.87,

&#x20; "slack\_minutes": -50,

&#x20; "urgency": "ACT\_NOW",

&#x20; "minutes\_until\_boarding\_closes": 145,

&#x20; "stable": true,

&#x20; "reason\_codes": \["BUFFER\_NEGATIVE", "DELAY\_GROWING"]

}



stable = whether the risk band stays the same when you move the ETA by ±1 sigma. If not, flag it. Recovery can then avoid spending money on a coin flip.

