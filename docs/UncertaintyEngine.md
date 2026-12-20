Job: turn data-quality flags into a bigger or smaller ETA window.



Step 1: hard gates (return early)

Condition	Result

phase is INVALID or DONE	can\_compute = false

expected\_arrival is null	can\_compute = false

arrival\_is\_actual = true	sigma = 0, confidence high (it is a fact now)

Departing train CANCELLED	pass through, Risk handles it

Step 2: sigma (how many minutes the ETA could be off)



Sigma is the typical error of the ETA, in minutes. Start with simple additive rules:



python

minutes\_to\_arrival = (expected\_arrival - emitted\_at).total\_seconds() / 60



\# Further away = less predictable

sigma = 5 + 0.1 \* minutes\_to\_arrival



\# Old data = less predictable

sigma += 0.5 \* staleness\_minutes



\# Flags widen it

if frozen:            sigma += 15

if jump\_unconfirmed:  sigma += 10

if source\_conflict:   sigma += 10



\# Delays are skewed: trains run late more than early

sigma\_late  = sigma \* (1.3 if delay\_trend == "GROWING" else 1.0)

sigma\_early = sigma \* (0.5 if delay\_trend == "GROWING" else 0.8)



Why split late and early? A growing delay can get much worse, but it rarely recovers fast. A symmetric window would be wrong.



Step 3: confidence (0 to 1)



Multiply penalty factors. Multiplying is simple and explainable: every penalty shows up in a list.



python

confidence = 1.0

penalties = \[]



def penalize(name, factor):

&#x20;   global confidence

&#x20;   confidence \*= factor

&#x20;   penalties.append({"code": name, "factor": factor})



penalize("STALE", math.exp(-staleness\_minutes / 60))

if frozen:                 penalize("FROZEN", 0.6)

if jump\_unconfirmed:       penalize("JUMP\_UNCONFIRMED", 0.7)

if source\_conflict:        penalize("SOURCE\_CONFLICT", 0.6)

if not movement\_verified:  penalize("NOT\_MOVING\_VERIFIED", 0.7)

if missing\_fields:         penalize("MISSING\_FIELDS", 0.8)

if not platform\_confirmed: penalize("PLATFORM\_UNCONFIRMED", 0.9)



Then map to an enum so Recovery doesn't compare floats: HIGH (≥0.75), MEDIUM (0.5–0.75), LOW (<0.5).



Output

json

"uncertainty": {

&#x20; "can\_compute": true,

&#x20; "confidence": 0.66,

&#x20; "confidence\_level": "MEDIUM",

&#x20; "eta\_window": {

&#x20;   "expected": "2026-12-20T13:15:00+05:30",

&#x20;   "sigma\_late\_min": 44.2,

&#x20;   "sigma\_early\_min": 17.0

&#x20; },

&#x20; "departing\_sigma\_min": 3.0,

&#x20; "penalties": \[{"code": "STALE", "factor": 0.66}]

}



Honest warning: every constant here (0.1, 0.5, 15, 0.6) is a guess. Put them all in one config file, not inside functions. Later, replay real NTES data and tune them against what actually happened. Never present them as scientific.

