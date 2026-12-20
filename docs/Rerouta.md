Rerouta is an agentic, multimodal journey recovery system that monitors connecting train journeys, predicts connection failures under uncertain railway conditions, and autonomously explores alternative trains, buses and road transport to find the most practical way for passengers to reach their destination.



1\. Journey Monitor



\- Tracks the passenger's trains and pulls the latest delay, platform, and ETA at each stop.

\- Detects changes since the last check and triggers the rest of the pipeline.



2\. Uncertainty Engine



\- Checks how much we can trust the data: how old it is, whether the platform changed, and whether the transfer time and boarding cutoff are realistic.

\- Outputs a confidence level per data point, so later agents don't treat guesses as facts.



3\. Connection Risk



\- Takes the delay and the confidence flags and decides: will the passenger make the connecting train?

\- Outputs a risk score (safe / at risk / will miss) with the reasons behind it.



4\. Recovery Agent



\- Runs only when risk is high. Stage 1: finds ways to reach the connecting station (alternate train, bus, cab). Stage 2: if the connection is lost, plans a whole new journey.

\- Ranks the options by arrival time, cost, and how reliable the data is.



Production Layout :
Core (never changes):   Monitor → Uncertainty → Risk → Recovery

&#x20;                             │                            │

Ports (interfaces):   TrainData  Schedule  Bus  Cab  Notifier  LLM

&#x20;                             │                            │

Adapters:   Hackathon → Seed JSON files, mock bus/cab, console output

&#x20;           Production → licensed API / scraper, real providers, SMS/push

