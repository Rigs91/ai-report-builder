# Product Demo Script

## 30-second version
"Traditional BI tools make users build reports. This product makes users describe outcomes. You upload a messy CSV or XLSX, the system profiles it, proposes safe repairs, builds a semantic understanding of the dataset, asks what outcome you want in plain English, and generates a trustworthy report with deterministic numbers, visible methodology, and export-ready output. The goal is not to be a blank-canvas dashboard builder. The goal is to get a user from messy data to a polished answer fast, without hiding how the answer was built."

## 2-minute product story
"AI-First Report Builder is built for the very common workflow where someone has an operational export, a finance variance sheet, a survey file, or some other spreadsheet-shaped dataset, and they need a real report quickly. Today, that workflow is broken across spreadsheet cleanup, BI tools, manual chart building, and slide rewriting. Our product compresses that into one guided flow.

The first thing it does is profile the dataset. It does not pretend the data is clean. It shows what the file looks like, what the fields probably are, what is risky, and what needs review. Then it moves into safe, explainable repairs. The raw file stays intact, and every approved change is logged.

Once the data is trustworthy enough, the product builds a semantic model so the user can see the business meaning of the fields. Then the user simply describes the outcome they want. The system chooses a report archetype, computes the numbers deterministically, renders the report through fixed templates, and keeps the methodology visible throughout.

That means the user gets the speed benefits of AI for inference, planning, and wording, but the trust benefits of deterministic computation, inspectable formulas, and explicit caveats."

## 7-minute demo script

## Opening
"What you are looking at is a structured-first, outcome-first AI reporting workflow. The principle here is simple: we do not ask the user to build the report by hand. We ask them to tell the system what outcome they want."

## Step 1: Analyze
"We start with the upload and profiling step. This is intentionally diagnosis-first. The system inspects the file structure, field types, parse rates, null burden, duplicate risk, and likely field roles. It also tries to infer things like candidate measures, time fields, identifiers, and even the likely grain of the dataset.

The important thing is what it does not do. It does not silently clean the raw file. It does not pretend ambiguity does not exist. It surfaces confidence, evidence, blockers, and a readiness decision so the user understands whether the dataset is ready to move forward."

## Step 2: Fix
"The next step is repair. This is where the system turns profiling insight into reviewable repair actions. It can suggest things like trimming whitespace, normalizing blank strings, parsing dates, standardizing booleans, excluding unusable fields, or flagging duplicates.

Again, the trust boundary matters. Raw data stays preserved. Cleaned working data is separate. The user approves what should happen, and each approved action becomes part of the transformation log."

## Step 3: Model
"Once the working layer exists, the system builds a semantic model. This is the stage where technical field names become business-friendly concepts. Measures, dimensions, time grain, possible KPIs, and likely entities become visible.

This step is important because it gives the user a shared reporting language before they ask for an outcome. It reduces the chance that the system plans the right-looking report on top of the wrong understanding of the data."

## Step 4: Plan
"Now the user describes the outcome they want in plain English. Instead of saying 'build me a bar chart and a trend line,' they can say something like, 'Show the current incident trend, SLA risk, and which queue needs the most attention this week.'

The system translates that into an intent brief and then into a report plan. That report plan chooses an archetype, sections, metrics, visuals, supporting tables, and narrative goals. This is structured output, not arbitrary UI generation."

## Step 5: Report
"From there, deterministic code computes the report. This is where the product draws a hard line between AI and truth. The AI can help choose what kind of report to build and how to phrase the story, but all numbers, aggregations, and chart payloads come from deterministic computation.

The renderer then maps the plan and computed results into a fixed report template. That means the user gets a polished, executive-ready report without needing to design anything manually."

## Step 6: Refine
"After generation, the user can refine the report. If they want tighter wording, a different title, or a different emphasis, the system can support that. If a refinement request requires a real analytical change, the platform should recompute deterministically rather than quietly editing the story around stale numbers."

## Methodology and trust rail
"At every stage, methodology remains visible. The user can inspect what was inferred, what was changed, what was excluded, what formulas are being used, and what caveats remain. That is one of the core differentiators of the product. We are not just generating a report. We are generating a report that can be trusted."

## Why this is different
"What makes this product different is not that it uses AI. A lot of products use AI now. What makes it different is where it draws the line. It uses AI for inference, planning, and wording, but not for numerical truth. It gives the user a guided flow instead of a blank canvas. And it treats data repair, methodology, and presentation quality as first-class product behaviors."

## Close
"The simplest way to describe the product is this: give us your messy tabular data and tell us the outcome you want. We will help you get to a trustworthy report faster, with clearer lineage and better default presentation than a general-purpose BI workflow."

## Short investor or stakeholder framing
"The wedge is messy, reportable operational data where the user needs a trustworthy answer fast. The product replaces spreadsheet cleanup plus BI assembly plus slide rewriting with one local-first guided flow. The moat is not a fancy chart canvas. The moat is trust, structured planning, deterministic computation, and premium renderer-owned reporting."

## Internal product team framing
"When we make roadmap decisions, the right question is not 'can we automate more?' The right question is 'does this make the path from messy data to trustworthy report clearer, safer, and more presentation-ready?' If the answer is no, it is probably not core to the product."
