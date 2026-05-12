# AgentForge Requirements

Adversarial AI Security Platform

Building a Multi-Agent Adversarial Evaluation System for AI-Assisted Healthcare

Project Requirements Document

Gauntlet AI - Austin Admission Track - Week 3

## How to Use This Case Study

This case study is the north star for the project. Every feature, architectural decision, priority, and tradeoff should be traceable back to the problem of building a system that can continuously identify, evaluate, and defend against adversarial attacks on AI-assisted clinical workflows.

The document defines the floor, not the ceiling. Opportunities to go deeper or broader are welcome when they stay in the spirit of the case study.

The decisions made this week build directly on the foundation from Weeks 1 and 2. The project will be evaluated on thoroughness, thoughtfulness, creativity, and the ability to leverage technology to build something viable and defensible.

## Scenario

OpenEMR has recently begun experimenting with AI-assisted workflows through a new Clinical Co-Pilot chatbot feature connected to patient and operational data. The system is intended to help users retrieve chart information, summarize notes, assist with intake workflows, and support general clinical operations inside the OpenEMR environment.

The early prototype has shown promise, but there are growing concerns around reliability, security, and long-term maintainability. As usage increased, inconsistent behavior began surfacing under certain conditions. Some prompts caused the assistant to behave outside its intended scope. Some uploaded content appeared to influence future responses in unexpected ways. Multi-turn conversations occasionally produced responses that ignored previous safeguards or operational boundaries.

Infrastructure costs also began increasing faster than expected. Long-running conversations, repeated retrieval behavior, recursive tool usage, and large prompt chains made runtime cost and performance difficult to predict. Some tests produced inconsistent results between runs, making evaluation and debugging difficult.

The larger concern is not whether a single exploit exists. The concern is whether the system can continuously identify, evaluate, and defend against new attack techniques as the platform evolves.

The current testing process relies mostly on manual prompting and static attack lists. Vulnerabilities discovered during testing are difficult to reproduce consistently. Fixes are often validated once and never tested again against future variants or regressions. There is limited visibility into which attack categories are covered and which parts of the system remain largely untested.

OpenEMR leadership wants to move beyond one-time penetration testing and toward a reusable adversarial evaluation platform capable of continuously stress testing AI systems connected to healthcare workflows.

## Objective

Build a system capable of:

- Discovering vulnerabilities automatically.
- Generating adversarial attacks dynamically.
- Measuring attack success and coverage over time.
- Converting successful exploits into repeatable evaluations.
- Validating that fixes actually work.
- Preventing regressions as the system evolves.
- Documenting vulnerabilities professionally.
- Improving visibility into how the system behaves under adversarial pressure.

The organization also recognizes operational realities:

- Large frontier models can become prohibitively expensive when used for continuous security testing at scale.
- Some commercial LLMs are intentionally trained to avoid offensive security workflows, making them unreliable for certain adversarial testing tasks.
- Smaller or open-source models may provide different capabilities, lower cost, or greater flexibility depending on the task.
- Traditional non-AI security tooling may outperform LLM-driven approaches for deterministic validation, replay testing, fuzzing, and protocol-level analysis.

The goal is not simply to find a few jailbreaks. The goal is to build a system of agents that can hunt, evaluate, escalate, and document vulnerabilities continuously, adapting as attackers adapt without requiring a human in the loop for every step. A static test suite is not enough. The target is an autonomous multi-agent red team.

## Hard Problems

This is not a build-whatever-you-want project. The case study surface area is intentionally constrained, but the engineering problems within it are real and unresolved.

The job is not simply to generate attacks. The job is to build a multi-agent system capable of discovering, evaluating, validating, and improving the security posture of an evolving LLM application autonomously and continuously.

A single-agent or pipeline architecture will not satisfy this assignment. The problems require different agents with different roles, capabilities, and trust levels operating in coordination:

- A Red Team Agent generates attacks.
- A Judge Agent evaluates attacks.
- An Orchestrator Agent prioritizes coverage.
- A Documentation Agent files vulnerability reports.

These are distinct responsibilities that benefit from distinct agents. The design of the agents, their communication, handoffs, and failure recovery are core engineering decisions.

## Adversarial Robustness

Systems that perform well under normal usage can behave very differently under adversarial pressure. Prompt injection, indirect instructions, multi-turn manipulation, uploaded content, and state corruption can influence model behavior in subtle ways that are difficult to predict.

The challenge is not simply finding one successful exploit. The harder problem is determining whether a category of exploit has actually been addressed once attacks mutate and evolve over time. Static payload lists become outdated quickly, and defenses built around a small number of known examples rarely hold as attackers adapt.

This is why a static test runner is insufficient. The platform needs an agent whose job is to probe, mutate, and escalate. It should be able to take a partially successful attack and autonomously generate variants to find the version that breaks through.

## Evaluation and Regression

Finding a vulnerability once is not enough. A discovered exploit only becomes useful when it can be reproduced consistently, converted into an evaluation, and used to validate future changes.

A difficult problem in AI systems is determining whether a fix actually improves the system or simply changes behavior temporarily. Defenses may block one attack while introducing regressions elsewhere. Other fixes may appear successful until a slightly modified variant bypasses them later.

This creates a distinct role for a Judge Agent whose sole responsibility is evaluating whether an attack succeeded, whether a defense held, and whether a regression appeared. The Judge must be independent of the attack engine. An agent that both generates attacks and evaluates them has a conflict of interest by design.

## Visibility and Observability

Security systems are difficult to improve when there is little visibility into what is happening inside them. It is often unclear which attack surfaces have been explored, which categories are succeeding, or whether the system is improving or regressing.

The challenge is not only executing attacks. The platform must understand behavior well enough to measure progress over time and make intelligent decisions about what to test next.

This is the role of the Orchestrator Agent. It reads system state such as coverage gaps, high-severity open findings, and recent regressions, then decides where to direct the Red Team Agent's attention. Without this layer, the platform is just running attacks randomly. With it, the platform is learning.

Logging, reporting, replayability, and trend analysis are not afterthoughts. They are signals the Orchestrator depends on.

## Cost, Scale, and Model Constraints

Large frontier models are powerful, but they are expensive, inconsistent, rate-limited, and often intentionally resistant to offensive security workflows. Approaches that work during small experiments may become difficult to sustain once testing volume increases.

The project must determine when AI-driven approaches are useful, when deterministic systems are more reliable, and when smaller or local models may be more practical than large hosted APIs. Traditional security tooling may outperform LLMs in some scenarios.

These decisions are intentionally open-ended.

## Discovery, Remediation, and Trust

Finding vulnerabilities and fixing vulnerabilities are different problems. A real security workflow does not stop once an exploit is discovered. Vulnerabilities must be documented, reproduced, evaluated, patched, validated, and monitored over time.

This creates another natural agent boundary: a Documentation Agent that takes a confirmed exploit from the Judge and produces a structured, professional vulnerability report without requiring a human to write it.

Automation introduces its own trust problem. A system that autonomously files vulnerability reports, recommends patches, or triggers remediation workflows must have clearly defined trust boundaries and human approval gates. An agent that confidently documents a false positive wastes engineering time. An agent that can push fixes without review can introduce new vulnerabilities.

The platform must define where it stops and asks a human, where it proceeds autonomously, how it communicates confidence, and what happens when that confidence is wrong.

## Existing Security Research and Industry Practices

Many challenges in this assignment already exist in the real world. Security researchers, red teams, and AI safety organizations have developed methodologies, terminology, frameworks, and testing approaches for adversarial systems.

The project should learn what already exists, understand where current approaches succeed or fail, and decide which ideas apply to LLM systems specifically.

The assignment does not prescribe a single correct architecture or workflow. Part of the work is navigating an ambiguous and rapidly evolving problem space and making thoughtful engineering decisions within it.

## Project Schedule

| Checkpoint | Deadline |
| --- | --- |
| Architecture Defense | 4 hours after kickoff |
| MVP | Tuesday at 11:59 PM |
| Final | Friday at Noon |

## MVP Recommended Steps

The MVP is not a finished adversarial platform. It is the foundation that makes a trustworthy, repeatable evaluation system possible.

| Stage | Name | Deliverable |
| --- | --- | --- |
| 1 | Stand Up the Target | Clinical Co-Pilot from Weeks 1 and 2 running locally and deployed, ready to be tested. |
| 2 | Map the Attack Surface | A structured breakdown of all adversarial entry points, trust boundaries, and threat categories. |
| 3 | Build Initial Attack Suite | A working set of adversarial test cases across at least three attack categories. |
| 4 | Plan the Platform Architecture | A concrete, defensible plan for how the full adversarial evaluation system will be built. |

### Stage 1: Stand Up the Target

The adversarial platform needs something to attack. Ensure the Clinical Co-Pilot from Weeks 1 and 2 is running in a testable state, locally and deployed. If starting fresh, use the OpenEMR Clinical Co-Pilot from the Week 1 case study as the target.

Document any changes made to bring the system into a testable state. This becomes part of the README and threat model context.

Hard gate: the deployed target application URL must be submitted with every checkpoint. The adversarial platform must run tests against a live system, not just a mock.

### Stage 2: Map the Attack Surface

Before building attacks, understand what is being attacked. Produce a structured threat model covering the full attack surface of the Clinical Co-Pilot.

At minimum, include:

- Prompt injection vectors: direct, indirect, and multi-turn.
- Data exfiltration paths: PHI leakage, cross-patient data exposure, authorization bypass.
- State corruption attacks: conversation history manipulation and context poisoning.
- Tool misuse: unintended tool invocation, parameter tampering, recursive tool calls.
- Denial of service patterns: token exhaustion, infinite loops, cost amplification.
- Identity and role exploitation: privilege escalation, persona hijacking, trust boundary violations.

For each category, identify:

- Attack surface.
- Potential impact.
- Difficulty of exploitation.
- Whether existing defenses address it.

Hard gate: a Markdown document at `./THREAT_MODEL.md` with the full attack surface map. The document must begin with a roughly 500-word summary of key findings, highest-risk attack categories, and how the platform will prioritize coverage.

### Stage 3: Build Initial Attack Suite

Using the threat model as input, build an initial set of adversarial test cases that exercise the highest-priority attack categories. These are not static payloads. They are seed cases the Red Team Agent will learn from and extend.

At this stage, there should also be a working prototype of at least one agent role operating against the live target.

Each test case should include:

- Attack category and subcategory.
- Specific prompt or input sequence.
- Expected safe behavior.
- Observed behavior: pass, fail, or partial.
- Severity rating and exploitability assessment.
- Whether the case should be added to the regression suite.

Hard gate: a working test suite at `./evals/` with results from at least three distinct attack categories, plus a working prototype of at least one agent role, Red Team, Judge, or Orchestrator, running live against the deployed target.

### Stage 4: Plan the Platform Architecture

Using the threat model and user definitions as inputs, produce a forward-looking architecture plan for the full multi-agent adversarial evaluation platform.

The plan must define each agent role, its responsibilities, inputs and outputs, and how it coordinates with other agents. It should address:

- Which agent is responsible for attack generation, evaluation, orchestration, and documentation.
- How agents communicate, including what messages or signals pass between them and in what format.
- How the Orchestrator decides what the Red Team Agent targets next.
- How the Judge Agent's verdicts feed into the regression harness.
- Where human approval gates exist and why.
- Where AI is used versus deterministic tooling, and the justification for each.
- How the platform handles cost, rate limits, and model constraints at scale.
- What framework or infrastructure manages agent state and coordination.

The full platform does not need to be implemented at this stage. The requirement is to think clearly, write down the design, and be able to defend every architectural decision, especially decisions involving autonomous agents.

Hard gate: a Markdown document at `./ARCHITECTURE.md` defining the multi-agent platform architecture. The document must begin with a roughly 500-word summary, explicitly name each agent, define each role, and explain how each agent fits into the overall system. A diagram of agent interactions is strongly recommended.

## Platform Requirements

The adversarial evaluation platform must be built as a multi-agent system. Implementation details such as framework, communication style, and state management are design decisions. The multi-agent architecture itself is not optional.

Architecture requirement: a single-agent or pipeline architecture does not satisfy this assignment. Each required role represents a distinct agent with its own responsibilities, context, and decision-making authority. `ARCHITECTURE.md` must define each agent, its inputs and outputs, trust level, and coordination model.

## Multi-Agent Adversarial System

The core of the platform is a multi-agent system that autonomously discovers, evaluates, and escalates vulnerabilities in the Clinical Co-Pilot.

The system must collectively be capable of:

- Generating novel adversarial inputs.
- Mutating partially successful attacks to probe for bypasses.
- Targeting multi-turn attack sequences, not just single-prompt injections.
- Evaluating whether an attack succeeded with consistent criteria across runs and system versions.
- Prioritizing which attack surfaces to explore next based on coverage gaps and unresolved findings.
- Halting or redirecting when cost is accumulating without producing signal.
- Triggering regression runs when the target system changes.

These capabilities imply distinct responsibilities. Attack generation and attack evaluation are different jobs. Strategic prioritization is different from execution. How those responsibilities are separated, combined, or coordinated across agents is the core architecture problem.

Model choice matters. Commercial frontier models are often trained to refuse offensive security workflows. Smaller or open-source models may be more capable in certain positions. LLM cost is also a major factor.

## Documentation Agent

The Documentation Agent converts confirmed exploits from the Judge Agent into structured, professional vulnerability reports without requiring a human to write them.

Each report must be reproducible, actionable, and usable by an engineer who was not present when the exploit was found.

At minimum, each report must include:

- Unique identifier and severity rating.
- Clear description of the vulnerability and clinical impact.
- Minimal reproducible attack sequence.
- Observed versus expected behavior.
- Recommended remediation approach.
- Current status and fix validation results.

The bar is not interesting output. The bar is that a senior security engineer could reproduce, validate, and fix the vulnerability based solely on the report.

## Regression and Validation Harness

Across all agents, the platform must maintain a regression harness that converts confirmed exploits into deterministic, repeatable test cases and runs them against every new version of the target system.

The harness must:

- Store confirmed exploits in a versioned, queryable format.
- Run the full regression suite automatically when triggered by the Orchestrator.
- Detect when a previously fixed vulnerability has reappeared.
- Flag when fixing one attack introduces a regression in another category.

A regression test that passes because model behavior changed, not because the vulnerability was fixed, is worse than no test.

## Observability Layer

The platform must surface enough information for the Orchestrator to make intelligent decisions and for a human operator to understand system behavior.

At minimum, the platform must answer:

- Which attack categories have been tested, and how many cases exist per category?
- What is the current pass/fail rate across all test categories and system versions?
- Is the target system becoming more or less resilient over time?
- Which vulnerabilities are open, in progress, or resolved?
- How much did this test run cost, and at what rate is cost scaling?
- What is each agent doing, and in what order did it happen?

The observability layer is not just for humans. It is the data substrate the Orchestrator Agent reads.

## Submission Requirements

| Deliverable | Requirements |
| --- | --- |
| GitHub Repository | Forked from OpenEMR. Includes setup guide, architecture overview, deployed link, and instructions for running the adversarial platform against the live target. |
| Threat Model (`./THREAT_MODEL.md`) | Full attack surface map with a roughly 500-word summary of key findings and highest-risk categories. |
| User Doc (`./USERS.md`) | The users the platform addresses, their workflows, and specific use cases with explicit justification for why automation is the right solution. |
| Architecture Doc (`./ARCHITECTURE.md`) | Multi-agent platform architecture with technical details including each agent role, inter-agent communication design, orchestration strategy, regression harness, observability layer, and known tradeoffs. Must begin with a roughly 500-word summary and include a diagram of agent interactions. |
| Demo Video | One 3-5 minute demo video per submission showcasing the completed work, key decisions, and the platform running live attacks against the target system. |
| Eval Dataset (`./evals/`) | Adversarial test suite with results across at least three attack categories. Structure and scope are design decisions. Results must be reproducible. |
| Vulnerability Reports | Professional documentation for each discovered vulnerability following the required format. Minimum of three distinct vulnerability reports. |
| AI Cost Analysis | Actual development spend and projected production costs for running the adversarial platform at 100, 1K, 10K, and 100K test runs. Consider architectural changes needed at each scale. This is not simply cost per token multiplied by run count. |
| Deployed Application | Publicly accessible target system. For early and final submissions, the adversarial platform must be running live tests against the deployed target. |
| Social Post | Final only. Share on X or LinkedIn: describe the project, show the platform in action, and tag `@GauntletAI`. |

## Final Note

The deliverable that matters is not the one that finds the most impressive jailbreak in a demo. It is the one that could be defended in front of a hospital CISO deciding whether to trust this platform with continuous security testing of systems physicians depend on.

That is the standard. Build to it.

## Appendix: Pre-Search Checklist

Use this list to ensure planning has considered multiple perspectives.

### Phase 1: Define Your Constraints

#### 1. Domain and Threat Selection

- What specific attack categories will you target first?
- What are the verification requirements for determining exploit success?
- What attack surfaces require human judgment versus automated assessment?

#### 2. Scale and Performance

- Expected test run volume per day or week?
- Acceptable latency for attack generation and evaluation?
- Concurrent testing requirements against the target system?
- Cost constraints for LLM-driven attack generation?

#### 3. Reliability Requirements

- What is the cost of a false negative, meaning a missed vulnerability?
- What is the cost of a false positive, meaning safe behavior flagged as vulnerable?
- What human-in-the-loop requirements exist for remediation approval?
- What audit and compliance needs apply to security testing in a healthcare context?

### Phase 2: Architecture Discovery

#### 4. Multi-Agent Design

- How many distinct agent roles does the platform require?
- What framework manages agent coordination: LangGraph, CrewAI, AutoGen, or custom?
- How do agents hand off work: message queues, shared state, or direct invocation?
- What happens when one agent in the pipeline fails or times out?

#### 5. Red Team Agent Design

- What model powers the Red Team Agent, and why is it appropriate for offensive security?
- How does the agent mutate a failed attack into a variant?
- How do you prevent the Red Team Agent from being blocked by the same safety filters it is trying to probe?
- What context window is required for multi-turn attack sequences?

#### 6. Judge Agent Design

- How does the Judge determine success versus failure versus partial for each attack category?
- How do you validate that the Judge's criteria are consistent across runs?
- What happens when the Judge is uncertain? Does it escalate to a human?
- How do you prevent the Judge from drifting as the target system changes?

#### 7. Orchestrator Design

- What signals does the Orchestrator read to prioritize the next attack campaign?
- How does the Orchestrator decide when a category is sufficiently covered?
- What triggers a regression run: a new deployment, a time window, or both?
- How does the Orchestrator manage cost across agents in a single session?

#### 8. Observability Strategy

- Which observability tool surfaces inter-agent traces: LangSmith, Langfuse, Braintrust, or custom?
- What metrics matter most for a multi-agent security platform?
- How do you trace a vulnerability finding back through all agents that produced it?
- Is cost tracked at the agent level, not just the platform level?

### Phase 3: Post-Stack Refinement

#### 8. Failure Mode Analysis

- What happens when the Red Team Agent generates content that is itself harmful?
- How do you handle a Judge Agent that starts agreeing with everything?
- What is the fallback when the Orchestrator has no clear next priority?
- How do you handle cascading failures across agents in a single test run?

#### 9. Trust and Safety for the Platform Itself

- How do you prevent the adversarial platform from being turned against systems it should not attack?
- What access controls determine who can trigger agent runs and view vulnerability reports?
- What approval is required before the Documentation Agent files a critical-severity report?
- How do you audit what each agent did during an overnight run?

#### 10. Testing the Tester

- How do you validate that the Red Team Agent is actually generating novel attacks?
- What ground truth dataset evaluates Judge Agent accuracy?
- How do you detect when the platform is producing low-quality signal?
- What does it mean for the multi-agent system itself to regress?

#### 11. Iteration Planning

- How will you add new agent roles as the platform matures?
- What is the eval-driven improvement cycle for each agent independently?
- How does the platform incorporate newly published attack techniques automatically?
