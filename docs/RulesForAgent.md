Rule 1: one growing envelope



Each stage adds its own section and never edits earlier ones.



json

{

&#x20; "facts": { ...Monitor output, untouched... },

&#x20; "uncertainty": { ...added by Uncertainty Engine... },

&#x20; "risk": { ...added by Connection Risk... }

}



Recovery then reads everything from one object. Nothing gets lost between stages.



Rule 2: null means unknown, never zero



If expected\_arrival is null, Risk must output risk\_level: "UNKNOWN", not SAFE. This is the same rule as your Monitor doc, extended to every stage.

