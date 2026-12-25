# LakeRide: the business case

[Back to the README](../README.md)

LakeRide is a fictional ride-hailing company. Riders book trips in the app, drivers accept them, Stripe takes the payment and pays the driver, and a support team handles anything that goes wrong. Every number in this repository is synthetic.

This page explains the business behind the reference project: who owns which data, how the systems connect, and one story you can walk someone through in about ten minutes.

## The problem

LakeRide grew city by city. Each team bought or built its own tools, and each tool exports data in its own way.

- **Finance** reports revenue from Stripe. **Operations** reports trips from the app. On a bad week the two numbers do not agree, and nobody can say which is right.
- A rule like "a refund can never exceed the charge" lives in someone's head or in one notebook, not anywhere the next engineer will find it.
- When a feed is late, dashboards still show yesterday's figure with today's date on it.
- Driver documents (licences, background checks, expense receipts) arrive as PDFs and photos. They hold personal data and are not governed like tables.
- **AI agents inherit all of this.** Ask an agent "what is net revenue?" and it can only answer from what is written down. If the definition lives in someone's head, it guesses.

The goal is not one central team doing everything. Each domain keeps owning its data; the platform gives every team the same way to describe, check and publish it. The same definitions serve people and AI agents: one specification, read by both.

## Who owns what

| Domain | Owner | Systems | What they send |
| --- | --- | --- | --- |
| Marketplace | Platform Data Engineering | LakeRide app | Trip requests and driver telemetry as streams; trips, cancellations, rider and driver profiles as CSV and JSON |
| Payments | Finance Engineering | Stripe, driver expenses | Charges, refunds and payouts as CSV; expense receipts as images |
| Operations | Trust & Safety Team | Onboarding, Checkr, Trust & Safety, Zendesk, Twilio | Driver documents as PDFs and images, incident reports as Word files, background checks, support tickets and SMS logs as CSV |
| Marketing | Growth Team | Google Ads, Meta Ads, Google Analytics, HubSpot | Campaign spend, app sessions, email and push results as CSV |
| Business | Revenue Operations | Salesforce | Accounts, contacts, opportunities, contracts and cases as JSON |
| Reference | Platform Data Engineering | Internal | Cities, vehicle types, dates and other shared lists as CSV |
| Shared | Platform Data Engineering, for Finance and Operations consumers | — | Cross-domain products built from the others |

Ownership is declared in each domain's `_domain.yaml`, with a contact and alert channel, so a failed check reaches the team that can fix it.

## How the systems connect

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/lakeride_systems_dark.svg">
  <img alt="LakeRide systems: Marketplace, Payments and Reference feed Daily revenue; Marketplace and Reference feed Marketplace health, which also reads Daily revenue; Marketplace, Payments and Operations feed Driver 360; Marketing feeds Acquisition cost; Business has no shared product yet" src="images/lakeride_systems_light.svg" width="640">
</picture>

*Each domain circle is sized by its number of contracts. Lines show which domains each Shared product reads from, taken from the table paths in its contract. Marketplace health also reads Daily revenue. Business (Salesforce) feeds no Shared product yet.*

Three keys hold the estate together:

- **`trip_id`** links a Stripe charge to the trip it paid for. That join is how revenue gets a city and a vehicle type.
- **`driver_id`** links trips, payouts, background checks and onboarding documents into one view of a driver.
- **`city_code`** links everything to the Reference city list, so "London" means the same row on every report.

Each system lands its files in its own folder, moves through Bronze (as received), Silver (cleaned, checked, de-duplicated) and Gold (facts and dimensions), and publishes into its own database. The Shared products read across domains and run only after the systems they depend on.

## Business ontology

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/lakeride_ontology_dark.svg">
  <img alt="LakeRide business ontology: 11 concepts; Trip, Charge, Driver, City and Zone have the most links" src="images/lakeride_ontology_light.svg" width="760">
</picture>

*The core concepts only; every one is listed below. Circle size is how many Silver contracts carry the concept's identifier. A shared column name is a hint, not proof of a valid join; the relationships below say how each one joins.*

### Concepts

| Concept | Meaning | Identifier | Owner | Contract |
| --- | --- | --- | --- | --- |
| Rider | A person with a LakeRide account who books trips. | `rider_id` | Marketplace | [`silver_lakeride_rider_profiles`](../contracts/marketplace/lakeride/contracts/silver/silver_lakeride_rider_profiles.yaml) |
| Driver | A person who carries out trips in their own vehicle. | `driver_id` | Marketplace | [`silver_lakeride_driver_profiles`](../contracts/marketplace/lakeride/contracts/silver/silver_lakeride_driver_profiles.yaml) |
| Trip request | A rider asking for a ride, with the estimated fare and surge multiplier. | `request_id` | Marketplace | [`silver_lakeride_trip_requests`](../contracts/marketplace/lakeride/contracts/silver/silver_lakeride_trip_requests.yaml) |
| Trip | A completed ride, with fare, tip, distance and both ratings. | `trip_id` | Marketplace | [`silver_lakeride_trip_completed`](../contracts/marketplace/lakeride/contracts/silver/silver_lakeride_trip_completed.yaml) |
| Trip cancellation | A booked ride called off by the rider, the driver or the platform, with a reason and any fee. | `cancellation_id` | Marketplace | [`silver_lakeride_trip_cancellations`](../contracts/marketplace/lakeride/contracts/silver/silver_lakeride_trip_cancellations.yaml) |
| Location ping | One reading of a driver's position and speed. | `telemetry_id` | Marketplace | [`silver_lakeride_driver_telemetry`](../contracts/marketplace/lakeride/contracts/silver/silver_lakeride_driver_telemetry.yaml) |
| Rider app event | One action a rider took in the app, such as opening a screen. | `event_id` | Marketplace | [`silver_lakeride_rider_app_events`](../contracts/marketplace/lakeride/contracts/silver/silver_lakeride_rider_app_events.yaml) |
| Charge | Money taken from a rider for a trip, and whether it was collected. | `charge_id` | Payments | [`silver_stripe_charges`](../contracts/payments/stripe/contracts/silver/silver_stripe_charges.yaml) |
| Refund | Money returned to a rider against a charge. | `refund_id` | Payments | [`silver_stripe_refunds`](../contracts/payments/stripe/contracts/silver/silver_stripe_refunds.yaml) |
| Payout | Money sent to a driver's bank account. | `payout_id` | Payments | [`silver_stripe_payouts`](../contracts/payments/stripe/contracts/silver/silver_stripe_payouts.yaml) |
| Expense receipt | A receipt a driver sent in for fuel, charging or servicing. | `receipt_number` | Payments | [`silver_driver_expenses_receipts`](../contracts/payments/driver_expenses/contracts/silver/silver_driver_expenses_receipts.yaml) |
| Background check | A screening report on a driver, with its result and final decision. | `report_id` | Operations | [`silver_checkr_background_checks`](../contracts/operations/checkr/contracts/silver/silver_checkr_background_checks.yaml) |
| Driving licence | A driver's licence, read from the document uploaded at sign up. | `licence_no` | Operations | [`silver_onboarding_driving_licences`](../contracts/operations/onboarding/contracts/silver/silver_onboarding_driving_licences.yaml) |
| Insurance certificate | Proof that a driver's vehicle is insured, with the cover dates. | `policy_reference` | Operations | [`silver_onboarding_insurance_certificates`](../contracts/operations/onboarding/contracts/silver/silver_onboarding_insurance_certificates.yaml) |
| Incident report | A safety incident on a trip, with what happened and its estimated cost. | `incident_id` | Operations | [`silver_trust_safety_incident_reports`](../contracts/operations/trust_safety/contracts/silver/silver_trust_safety_incident_reports.yaml) |
| Support ticket | A question or complaint from a rider or driver, from first contact to solved. | `ticket_id` | Operations | [`silver_zendesk_support_tickets`](../contracts/operations/zendesk/contracts/silver/silver_zendesk_support_tickets.yaml) |
| Push notification | One marketing message sent to a rider's phone, with when it was delivered and opened. | `notification_id` | Marketing | [`silver_hubspot_push_notifications`](../contracts/marketing/hubspot/contracts/silver/silver_hubspot_push_notifications.yaml) |
| Campaign | A named piece of marketing LakeRide runs to win or keep riders, on one or more channels. | `campaign_id` | Marketing | [`gold_dim_campaign`](../contracts/shared/shared/contracts/gold/gold_dim_campaign.yaml) |
| Business account | A company that buys rides for its staff. | `Id` | Business | [`silver_salesforce_accounts`](../contracts/business/salesforce/contracts/silver/silver_salesforce_accounts.yaml) |
| Contact | A person at a business account. | `Id` | Business | [`silver_salesforce_contacts`](../contracts/business/salesforce/contracts/silver/silver_salesforce_contacts.yaml) |
| Opportunity | A possible sale to a business account, with its stage and amount. | `Id` | Business | [`silver_salesforce_opportunities`](../contracts/business/salesforce/contracts/silver/silver_salesforce_opportunities.yaml) |
| Business contract | A signed agreement with a business account, with a monthly commitment. | `Id` | Business | [`silver_salesforce_contracts`](../contracts/business/salesforce/contracts/silver/silver_salesforce_contracts.yaml) |
| Case | A support case raised by a business account. | `Id` | Business | [`silver_salesforce_cases`](../contracts/business/salesforce/contracts/silver/silver_salesforce_cases.yaml) |
| City | A city where LakeRide runs, with its time zone, currency and launch date. | `city_code` | Reference | [`silver_internal_city_master`](../contracts/reference/internal/contracts/silver/silver_internal_city_master.yaml) |
| Zone | A neighbourhood within a city, used for pickup and drop off. | `zone_code` | Reference | [`silver_internal_zones`](../contracts/reference/internal/contracts/silver/silver_internal_zones.yaml) |
| Vehicle type | A class of vehicle, with its seats and service tier. | `vehicle_type_code` | Reference | [`silver_internal_dim_vehicle_type_seed`](../contracts/reference/internal/contracts/silver/silver_internal_dim_vehicle_type_seed.yaml) |
| Cancellation reason | Why a trip was cancelled, who is responsible, and whether a fee applies. | `reason_code` | Reference | [`silver_internal_dim_cancellation_reason_seed`](../contracts/reference/internal/contracts/silver/silver_internal_dim_cancellation_reason_seed.yaml) |
| Currency | A currency, with its symbol and decimal places. | `currency_code` | Reference | [`silver_internal_dim_currency_seed`](../contracts/reference/internal/contracts/silver/silver_internal_dim_currency_seed.yaml) |
| Payment method | A way to pay, such as card or wallet, and whether it settles at once. | `payment_method_code` | Reference | [`silver_internal_dim_payment_method_seed`](../contracts/reference/internal/contracts/silver/silver_internal_dim_payment_method_seed.yaml) |
| Daily FX rate | The rate between two currencies on one day. | `rate_date` | Reference | [`silver_internal_fx_rates_daily`](../contracts/reference/internal/contracts/silver/silver_internal_fx_rates_daily.yaml) |
| Net revenue | What riders paid for completed trips, less what was refunded to them. | `net_revenue_amount` | Shared | [`gold_fact_revenue_daily`](../contracts/shared/shared/contracts/gold/gold_fact_revenue_daily.yaml) |
| Campaign touch | One contact a campaign made with a person, such as an email opened, a push delivered or a web visit. | `touch_id` | Shared | [`gold_fact_campaign_touch`](../contracts/shared/shared/contracts/gold/gold_fact_campaign_touch.yaml) |

### Relationships

| Relationship | Joins on | How many |
| --- | --- | --- |
| Rider places Trip request | `rider_id` | one to many |
| Rider takes Trip | `rider_id` | one to many |
| Driver carries out Trip | `driver_id` | one to many |
| Rider is named in Trip cancellation | `rider_id` | one to many |
| Driver is named in Trip cancellation | `driver_id` | one to many |
| Driver sends Location ping | `driver_id` | one to many |
| Rider generates Rider app event | `rider_id` | one to many |
| Trip is billed by Charge | `trip_id` | one to many |
| Driver is screened by Background check | `driver_id` | one to many |
| Driver holds Driving licence | `driver_id` | one to many |
| Driver is insured by Insurance certificate | `driver_id` | one to many |
| Driver is paid by Payout | `driver_id` | one to many |
| Driver claims Expense receipt | `driver_id` | one to many |
| Rider raises Support ticket | `rider_id` | one to many |
| Driver raises Support ticket | `driver_id` | one to many |
| Trip is reported in Incident report | `trip_id` | one to many |
| Charge is returned by Refund | `charge_id` | one to many |
| Charge is counted in Net revenue | `created_at` = `kpi_date` | many to many |
| Refund is taken off Net revenue | not recorded | many to many |
| Trip earns Net revenue | `city_code` | many to many |
| Rider receives Push notification | `rider_id` | one to many |
| Business account employs Contact | `Id` = `AccountId` | one to many |
| Business account is offered Opportunity | `Id` = `AccountId` | one to many |
| Business account signs Business contract | `Id` = `AccountId` | one to many |
| Business account raises Case | `Id` = `AccountId` | one to many |
| Contact is named in Case | `Id` = `ContactId` | one to many |
| City is divided into Zone | `city_code` | one to many |
| City hosts Trip | `city_code` | one to many |
| Vehicle type classifies Driver | `vehicle_type_code` = `vehicle_type` | one to many |
| Cancellation reason explains Trip cancellation | `reason_code` = `cancel_reason_code` | one to many |
| Currency prices Charge | `currency_code` = `currency` | one to many |
| Payment method pays Charge | `payment_method_code` = `payment_method_type` | one to many |
| Currency is quoted in Daily FX rate | `currency_code` = `base_currency` | one to many |
| Campaign reaches people through Campaign touch | `campaign_sk` | one to many |
| Rider is reached by Campaign touch | not recorded | one to many |
| City is home to Driver | `city_code` | one to many |
| Trip request starts in Zone | `pickup_zone_code` = `zone_code` | many to one |
| Trip ends in Zone | `dropoff_zone_code` = `zone_code` | many to one |
| Trip is tracked by Location ping | `trip_id` | one to many |
| Trip is asked about in Support ticket | `trip_id` | one to many |
| Charge is queried in Support ticket | `charge_id` | one to many |

### Shared vocabulary

These are the terms reports use. Each is defined once, in the contract named, so a word means the same thing on every dashboard.

| Term | Definition | Defined in |
| --- | --- | --- |
| Gross revenue | Sum of **succeeded** charges for completed trips, by the day the charge was created, in GBP | `gold_fact_revenue_daily` |
| Net revenue | Gross revenue minus **succeeded** refunds on those charges, in GBP | `gold_fact_revenue_daily` |
| Driver payouts | **Paid** payouts by arrival day, attributed to the driver's home city and vehicle type; not matched to individual trips | `gold_fact_revenue_daily` |
| Platform commission | LakeRide's take: 25% of gross revenue | `gold_fact_revenue_daily` |
| Requested trips, completed trips, cancellation rate | Activity by city and request date | `gold_mart_marketplace_health` |
| Acquisition cost | Ad spend divided by attributed new riders, per day, channel and campaign | `gold_mart_acquisition_cost` |

### Where the ontology has gaps

An honest ontology shows what is *not* connected:

- **Salesforce accounts and cases** carry no rider, driver or trip key, so business customers cannot yet be joined to the trips they paid for.
- **Ad campaigns** link to riders only through push notifications; there is no click-to-signup key, so acquisition cost is an aggregate, not per rider.
- **Twilio SMS logs** carry no rider or driver key in Silver.

Each gap is a question for the owning team, not a fix the platform can make alone.

## The story: "Why doesn't revenue match Stripe?"

Use this when you have ten minutes and one person from finance or data in the room. Every step points at a real file in this repository.

### 1. The question

Finance's Monday report shows net revenue by city. The finance lead asks the question every data team has heard: *"Where does this number come from, and why should I trust it?"*

Open [`gold_fact_revenue_daily`](../contracts/shared/shared/contracts/gold/gold_fact_revenue_daily.yaml). The answer is written down, not tribal: gross revenue is the sum of succeeded Stripe charges, joined to completed trips by `trip_id`; net revenue is gross minus succeeded refunds; one row per day, city and vehicle type, in GBP. Every amount is converted with that day's rate from `gold_fact_fx_rates_daily`; an amount with no rate is left out and counted in `unconverted_count`, never guessed.

*Talking point:* an AI agent asked the same question can read this same file, so its answer matches what a person would find.

### 2. Who owns the inputs

The charges come from Payments. Open [`payments/_domain.yaml`](../contracts/payments/_domain.yaml): the owner is Finance Engineering, with a named contact and alert channels. Trips come from Marketplace, owned by Platform Data Engineering. The revenue product itself sits in Shared: Platform Data Engineering builds and runs it, and Finance is the accountable business owner who signs off what "revenue" means.

*Talking point:* when the number is wrong, you know who to call before you open a notebook.

### 3. What gets checked before a charge counts

Open [`silver_stripe_charges`](../contracts/payments/stripe/contracts/silver/silver_stripe_charges.yaml):

- **`charge_id` is the primary key**, so a payment exported twice is counted once.
- **Amounts must be between 0 and 1,000,000**, and every charge needs a rider and a timestamp.
- **Currency must be one of eight listed codes.** A charge in any other currency is held back rather than counted.

Rows that fail go to a quarantine table with the rule they broke, and the clean rows carry on. Open the quarantine table after a run: each held row names its rule.

### 4. The rules on the answer itself

Back in the revenue contract, the output has its own checks:

- `refund_le_gross`: refunds for a day can never exceed that day's gross revenue.
- `net_revenue_non_negative`: net revenue never goes below zero.

*Talking point:* the input checks catch bad rows; these catch a bad join or a bad calculation. A row that breaks them is quarantined, not published.

### 5. When the data is late

Payments promises Bronze within two hours and Silver within five (`slo.freshness` in `payments/_domain.yaml`). If Stripe's export stops, the service-level check breaches and alerts Finance Engineering, instead of the dashboard quietly showing stale revenue.

### 6. Change it safely

Finance wants to accept a new currency. That is a one-line change to the accepted-values rule in the Silver charges contract, made on a branch and reviewed in a pull request like any code change. The [walkthrough](data-product-walkthrough.md#try-a-reviewed-change) shows the steps. With LakeLogic Platform you can instead ask a data agent in plain English. It proposes the edit, the change arrives as a pull request, and a person reviews it the same way.

### The close

Revenue is no longer a number someone produced. It has an owner, a written definition, checks on its inputs and on itself, a freshness promise, and a review process for changing any of them, and every team in the estate uses the same pattern. People and AI agents read the same file.

## Other stories in the same estate

- **Driver 360.** One driver's profile, payouts and background checks in one view, joined across Marketplace, Payments and Operations, with personal data classified at the source and an [erasure workflow](erasure-requests.md) that covers it.
- **Marketplace health.** Requests, completions, cancellation rate and revenue by city and day. The [walkthrough](data-product-walkthrough.md) follows it end to end.
- **Acquisition cost.** Spend from Google Ads, Meta Ads and HubSpot campaigns against attributed new riders, per day, channel and campaign.

## What this is not

LakeRide is a reference project with synthetic data. It shows the pattern; it does not prove production performance, financial accuracy or regulatory compliance. Confirm business definitions, currencies, permissions and service levels with the real owners before relying on any of it.
