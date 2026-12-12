# Ethics and reflection (semester project, half page)

Rameen Kashif (456834) | Manal Aslam (465734) | Zainab Ali Bangash (486688)

**Who is affected if the risk model delays some neighbourhoods.** Our risk-aware costs multiply
road costs by (1 + λ·P(delay)). Districts the network rates as risky — on our map the NE quadrant
(downtown) — become "expensive", so routes avoid them and the scheduler tends to serve them later
or in fewer trips. Residents there could systematically get later deliveries, even though the
model only learned that the *roads* are congested, not that the customers matter less. If the
training data under-represents a district (NE has only ~12 % of our simulated trips), its CPT rows
are noisier, and the bias can be strongest exactly where data is thinnest. Couriers are affected
too: risk-aware routes can be longer, and fatigue is one of our delay causes.

**Who is affected if the dispatcher gives a confident but wrong answer.** A manager who asks "is
the east corridor risky?" and gets an invented number, or who is told a reschedule succeeded when
the tool was never called, may send vehicles into a flooded area or promise customers a slot that
cannot be kept. Language models phrase wrong answers as fluently as right ones.

**Safeguards in our design.**
1. *Validation before execution*: every dispatcher tool call is checked against the instance
   (stop ids, zones, slot range, event types, unknown arguments); invalid calls are refused with an
   explanation instead of being silently repaired, and we measure the effect (with / without).
2. *Tools, not free text*: the LLM can only answer through our tested planners, CSP and network;
   numbers in its answers come from tool observations, which are logged in the trace.
3. *Hard constraints stay hard*: time windows, capacity and special-parcel rules are CSP
   constraints, so the risk model can reorder work but cannot drop a parcel's window.
4. *Measured fairness check*: on-time rate per zone can be read from the simulation logs; a
   service-level floor per zone would be the next step.
5. *Reproducibility and audit*: all numbers are seeded from our CMS IDs, LLM responses are cached and
   every Thought/Action/Observation trace is stored.

**Reflection.** The hardest bugs were modelling bugs, not code bugs: a scheduler that fitted trips
exactly to the planned cost left no slack for slips and delays, so lateness cascaded through the
day; a twist rule that was too strict made the stress test infeasible; and a rival that could
camp on an address dominated every metric. Each was found by measuring the system end to end
rather than trusting the design on paper.
