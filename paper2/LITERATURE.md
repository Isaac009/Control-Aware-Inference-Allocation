# Paper 2 | What should determine the next GPU batch?

**Targeted primary-source review • 13 December 2026**  
[Research question, derivation and study protocol](README.md) · [Illustrated brief](output/pdf/paper-2-brief.pdf)

## Finding

MotionServe already links the robot's planned motion to batch formation and measures successful tasks per hour. XInfer allows each request to carry its own response budget. Armory evaluates changes in physical output across a heterogeneous fleet. VLALagBench predicts task performance from latency, execution mode and task parameters. The central comparison for this project should combine these strengths.

**The open empirical question in the papers reviewed** is whether exchanging two feasible delivery times between otherwise matched requests changes terminal outcomes enough to guide real batching. The critical evidence would be predictable differences *within* a task and phase, including cases where all actions arrive before buffer exhaustion. A learned deadline, a phase rule or an ordinary queue-aware ranker could already capture that value.

### Scope and evidence standard

I searched the web and arXiv for combinations of shared GPU, robot fleet, VLA serving, action chunks, deadlines, inference priority, prediction of latency sensitivity, offloading, feedback scheduling, predictive triggering, time utility and adaptive replanning. I followed related-work links from Armory, MotionServe and XInfer. I prioritized work that changes the comparator, causal intervention or evaluation. The comparison is selective. It cannot establish priority or exclude parallel submissions.

Links below lead to primary text. Locators identify the parts used. A dated arXiv manuscript designates the version examined, with no inference about review status. Where an institutional or publication record was verified, it is identified separately. Each **Test** is a recommendation for this project. Published numerical results refer only to the authors' own settings.

## 1. Direct fleet competitors

### MotionServe | Start here

Wen, Zhang and Yuan, [*MotionServe: Efficient Multi-Robot Serving by Exploiting Robot Execution Slack*](https://arxiv.org/html/2611.30083v1), [23 November 2026 manuscript](https://arxiv.org/abs/2611.30083). §§3.2-3.3, Eqs. 3-7, §§4.1 and 4.5-4.7, Tables 2-4.

- **Mechanism.** MotionExec fits two segments to motion and gripper features, then observes near the change point. Remaining commands give the server a time budget. SlackBatch uses the queue, measured batch runtimes and transfer allowance to choose how long to wait and which groups to dispatch. During service the old commands continue. On return, elapsed indices of the new chunk are skipped.
- **Evidence.** The motion trigger does most of the work on success in the component study. SlackBatch adds stall reduction, especially at higher loads. The authors report 2,197 and 900 successful tasks per hour for X-VLA and OpenVLA-OFT at 96 simulated robots. They used one H200 for inference and three for simulation. Nominal action periods were sampled from 0.1 to 2.0 seconds. Their throughput cannot calibrate a 20 Hz control loop.
- **Test.** Use a common motion trigger, aligned executor, batch runtime table and candidate batches. Replace only the dispatch score. Also compare the full systems with their own optimized triggers. Count simulator resources separately. A fixed observation trigger alone is a weak baseline.

### Armory | Compare to weighted lookahead

Bansal et al., [*Action Chunk Scheduling for Batched Robot Policy Serving*](https://arxiv.org/pdf/2608.00337), §§3.1-3.3, Eqs. 10-13, §§4.1-4.2, Figs. 4 and 6, Appendix A.5. [Georgia Tech coauthor lab lists CoRL 2026](https://kexinrong.github.io/lab/publications/).

- **Mechanism.** A server mirror propagates action buffers, communication and GPU delays for candidate batches. Its reward weights executed control steps by task and its score accounts for GPU time. The main evaluation uses one-step lookahead.
- **Evidence.** The authors evaluate ten physical PiPER arms as well as LIBERO. Higher fast-task weight improved total output by about 18% in the one-fast physical setting. Homogeneous fleets offered little separation. In mixed fleets, faster-tier gains could cost slower-tier service.
- **Test.** Tune weights, maximum batch size and horizons on development workloads. Add phase-dependent weights and a state-conditioned weight with the same features as our predictor. Publish per-tier and worst-robot outcomes. Throughput and starvation can move in different directions.

### XInfer | A response budget can already change within a task

Zhang et al., [*Scaling VLA Serving Under Robotic Execution Constraints*](https://arxiv.org/html/2611.14969v1), [11 November 2026 manuscript](https://arxiv.org/abs/2611.14969). §§2.3, 3.1, 4.3, 6.1-6.5, Figs. 2, 8 and 10, Appendix A.

- **Mechanism.** The client supplies a response budget. The server prioritizes requests and controls stage admissions using remaining work, slack and concurrent interference. A budget, a frozen action prefix and the minimum send period have separate meanings.
- **Evidence.** In one delay-injection study, adding 200 ms reduced parcel output by 29.6%. The fleet tests include budget sequences derived from gripper events in 23 recorded episodes. Figure 2's parcel throughput is a projection combining service measurements with physical calibration. It is distinct from simultaneous physical fleet execution.
- **Test.** A learned one-deadline policy with an optimized weight and a phase-conditioned budget are serious controls. Run them with the same latency predictions. Measure the executed action change directly, since a faster response can sit behind a fixed prefix.

### Kairos | Confidence and waiting history

Dai et al., [*Kairos: A Scalable Serving System for Physical AI*](https://arxiv.org/html/2605.11381v1), [Microsoft Research, May 2026](https://www.microsoft.com/en-us/research/publication/kairos-a-scalable-serving-system-for-physical-ai/). §§3.1-3.2, Algorithm 1, Table 2, §§5.4-5.5.

- **Mechanism.** Late denoising revisions are confidence signals for choosing how much motion to execute. Server priority uses the fraction of elapsed task time spent waiting, grouped into buckets.
- **Evidence.** Table 2 separates scheduler and horizon changes. The trace replay keeps generated actions fixed. A physical delay check on a bimanual setup reports 13-14 successes in 20 trials at each tested load. That check has limited precision for small effects.
- **Test.** Include normalized wait, confidence if available before dispatch, and aging. Fixed playback can test queue mechanics. It cannot answer how a changed command alters the next observation.

### ROSA and Robion | Capacity and provisioning controls

Jiang et al., [*ROSA: A Robotics Foundation Model Serving System for Robot Factories*](https://arxiv.org/html/2607.01088v1), July 2026 manuscript, §§3.4, 4.1 and 4.3-4.4, Fig. 9. Adamopoulos et al., [*Efficient Vision-Language-Action Management and Serving for Robot Factories*](https://arxiv.org/html/2609.12075v1), September 2026 manuscript, §§4-5, Figs. 7-9.

- **Mechanisms.** ROSA assigns resources, invocation rates and batch configurations to meet service-level objectives (SLOs). Robion splits model stages, manages GPU resources and balances traffic. Both can change how much contention a fixed fleet creates.
- **Evidence.** ROSA distinguishes synthetic fleet scaling from small physical tests. Robion's batch and resource-partition studies show how configurations change the number of requests meeting service targets.
- **Test.** Tune the serving engine and try a simpler rate cap or larger batch before claiming scarcity. If either removes all consequential choices, report that operating region. An efficient baseline must be free to co-batch the two focal robots.

### Shared Wi-Fi | Timing can change before dispatch

Aun et al., [*Feed the Hungriest Robot First, but Not All at Once*](https://arxiv.org/html/2612.03963v1), December 2026 manuscript, §§5, 6.4, 6.7 and 8, Fig. 9.

- **Mechanism and evidence.** Synchronized batches can synchronize later uploads. A channel-aware scheduler spaces captures and adapts grouping. Its network simulation tests starvation and delivery age, with explicit limits on physical interpretation.
- **Test.** Isolate GPU timing with a wired or controlled link first. Timestamp capture, upload and handoff independently. Under wireless stress, account for correlated bursts before attributing improvements to the priority model.

## 2. What a useful response actually changes

### Real-time chunking | A controller can mask an apparent scheduling benefit

Black, Galliker and Levine, [*Real-Time Execution of Action Chunking Flow Policies*](https://papers.nips.cc/paper_files/paper/2025/file/300ccb2187dedd4edcc07f7e76d8e553-Paper-Conference.pdf), NeurIPS 2025, Fig. 3, Algorithm 1 and Figs. 5-6. RTC conditions a new chunk on the prefix that will already have executed. A past-delay buffer informs its prediction, and a minimum execution horizon limits switching. Its simulated delay and hardware studies motivate comparing against a controller that preserves motion continuity. **Test** both an executor that can immediately use a timely response and a qualified prefix-conditioned one. When two responses cannot alter the next executed command sequence, their arrival-time difference has no direct control value under fixed subsequent triggers. If delay also changes policy inputs, rerun the policy for that condition.

### VLALagBench | The strongest simple predictive baseline

Wen et al., [*VLALagBench: Understanding When and Why VLA Inference Latency Matters*](https://arxiv.org/html/2611.03103v2), [16 November 2026 revision](https://arxiv.org/abs/2611.03103). §§3.5-3.6, 4.2-4.4, 5.1-5.2, Eq. 1, Tables 2-3.

The authors distinguish stale observations from idle steps. They fit separate task and policy sensitivities and use them to choose an execution mode and horizon across four deployment settings in a set-down study. In the benchmark, idle steps extend the deadline to preserve an action budget. **Test** a calibrated task/phase model of staleness and idling. Keep a fixed wall-clock budget for fleet output. To justify state dependence, compare requests from the same task, phase, speed range and buffer class.

### Local alternatives | Spend fewer queries or move them

- [*Continue or Replan? Bernoulli-Continuation Policy Learning for Adaptive Horizon Execution*](https://arxiv.org/html/2608.03483v1), 2026 manuscript, Method, Tables 3-5. A head reuses policy features to decide continuation and learns from replanning efficiency and task outcomes. The authors report LIBERO tests with π0.5 and a component ablation on Hanging Mug. **Test** a local continuation model with the best common server, charging its training and query costs.
- [*React When You Need To*](https://arxiv.org/html/2609.22587v1), 2026 manuscript, §§IV-B-C, V, Table II. An event estimator compares current and anchor observations to advance inference and blend overlapping chunks. Fixed-gap tests show a trade between preserving motion and reacting promptly. **Test** scene change and gripper triggers. Earlier replacement may hurt, so estimate signed effects.
- [*Elastic Queries Reinforcement Learning*](https://arxiv.org/html/2606.14375v1), 2026 manuscript, §§3.2-3.4, 4.4, Fig. 6. A difficulty-aware adapter controls latent steering, denoising effort and execution duration. The authors compare against restricted variants and matched function evaluations. **Test** local compute adaptation if changing policy internals is allowed. Keep the central scheduler-only comparison frozen.
- [*Commit While Futures Agree*](https://arxiv.org/html/2610.07949v1), 2026 manuscript, §§3.2-3.3, 4.3, Table 4. Future agreement informs both the horizon and candidate choice. Its horizon-only ablation is strong on 24 LIBERO-Plus tasks. **Test** horizon-only and selection-only variants if the optional grant experiment uses multiple candidates.
- [*Refinement vs. Replanning*](https://arxiv.org/html/2611.19034v1), November 2026 manuscript, §§4-5, Table 1. For one SmolVLA setting, five versus two executed actions reduced counted arithmetic by 60.7% with 138 versus 139 successes in 160 attempts. The authors mark this replanning contrast as exploratory, with uncertainty in both directions. **Test** a tuned fixed horizon. Arithmetic savings alone cannot establish GPU throughput or equal task quality.

### Hardware timing | Avoid a paused-world result

[*VLA-HIL*](https://arxiv.org/html/2612.13613v1), December 2026 manuscript, §§IV-A-B and V-B, Fig. 5. An embedded board runs SmolVLA while a simulation host executes the commands. The paper distinguishes waiting for inference from advancing physics in continuous mode. CPU/GPU settings had task-dependent effects. **Test** action-boundary timing in both an intervention harness and an independently clocked fleet. Label hardware inference with simulated arms precisely.

## 3. Older work limits broad novelty claims

| Source and locator | What already exists | Implication for this paper |
|---|---|---|
| [Demirel et al., DeepCAS](https://arxiv.org/pdf/1803.02998), control-aware scheduling component and Fig. 2. [IEEE Control Systems Letters, 2018](https://ris.uni-paderborn.de/record/24151) | A learned scheduler allocates a limited number of communication channels to feedback loops to reduce control loss. The experiments use a structured estimation and control problem. | Include a direct queue-aware scorer with equal information. Learning control-aware priority is established. |
| [Liu et al., Network Scheduling and Control Co-Design for Multi-Loop MPC](https://people.kth.se/~kallej/papers/networked_control_tac19liu.pdf), IEEE TAC 2019, §§II-IV | Scheduling and constrained MPC are designed together for linear plants. Feasibility and stability results depend on the plant assumptions. | A returned grant influencing a controller has precedent. Do not transfer stability guarantees to learned action chunks. |
| [Mastrangelo, Baumann and Trimpe, Predictive Triggering](https://arxiv.org/pdf/1907.12300), 2019 manuscript, §§3-5, Figs. 2-3 | Agents estimate the probability of needing future communication. A priority rule allocates scarce transmissions. Cart-pole experiments also show limits under severe shortage. | Predicting future demand is an alternative to estimating the change in terminal success caused by serving earlier. |
| [Chen et al., Theoretical Foundations of Utility Accrual for Real-Time Systems](https://drops.dagstuhl.de/storage/00lipics/lipics-vol335-ecrts2025/html/LIPIcs.ECRTS.2025.17/LIPIcs.ECRTS.2025.17.html), ECRTS 2025, §§2.2 and 3 | Jobs can carry a utility function of response time. The specific model gives full utility through a deadline and allows utility to fall later. | A curve over time is established. Test whether the physical outcome varies even inside the conventional full-credit region. |
| [Wolfrath, Frink and Chandra, SneakPeek](https://joelwolfrath.com/files/papers/2025/sneakpeek.pdf), ACM SoCC 2025, Eq. 2, Figs. 2 and 5-8 | Request content updates expected model accuracy. Priority accounts for quality and deadline penalties. | Compare a content-dependent weight plus deadline. Our target is closed-loop completion under alternative handoff times. |

## Implication for submission

The stronger claim would require three observations together. First, on-time responses differ in physical value in the same task phase. Second, information available before dispatch predicts enough of that variation to improve actual decisions beyond a learned deadline and a direct ranker. Third, the advantage survives realistic batching, communication, overhead and service constraints. If only the first holds, the result is about the limits of serving metrics. If only the third holds, investigate engine efficiency and workload changes before attributing a control mechanism.
