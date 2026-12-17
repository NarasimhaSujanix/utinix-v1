"""The Supply Code (conditions of LT supply), written from ``world/facts.py``."""

from __future__ import annotations

from datetime import date

from utinix_synth.corpus.model import ALL_STAFF, Document
from utinix_synth.corpus.templates.fmt import number_words
from utinix_synth.world import facts
from utinix_synth.world.config import ORG_NAME, ORG_SHORT

TITLE = "Supply Code: Conditions of LT Supply (synthetic)"
EFFECTIVE = date(2025, 4, 1)


def supply_code() -> Document:
    f = facts
    body = f"""
Supply Code: Conditions of LT Supply for {ORG_NAME}. Code SC-2025. Made under the State
Electricity Regulatory Commission (synthetic) regulations on conditions of supply. These are the
rules {ORG_SHORT} staff apply to every LT consumer.

## 1. Scope and definitions

1.1 This Code applies to every low tension (LT) consumer of {ORG_SHORT} and to every applicant
for a new LT connection.

1.2 In this Code, "Tariff Order" means the Retail Supply Tariff Order in force; "section
officer" means the Junior Engineer in charge of the section; "sub-divisional officer" (SDO) means
the officer in charge of the sub-division; "arrears" means any amount billed and not paid by the
due date.

## 2. New LT connection

### 2.1 Application

2.1.1 An application for a new LT connection is made on Form A online, through the consumer
app, or at the section office. A complete application has: proof of ownership or occupancy of the
premises; proof of identity; a passport-size photograph; the wiring completion and test
certificate of a licensed electrical contractor; and, for non-domestic supply, the trade licence.

2.1.2 The section office checks the application on the day it is received and gives a dated
acknowledgement with an application number. An incomplete application is returned within two
working days with a list of what is missing; the time limits below run only from the date the
application is complete.

### 2.2 Inspection and estimate

2.2.1 The section officer inspects the premises and the nearest point of supply within three
working days of a complete application.

2.2.2 If the connection can be given from the existing network, no estimate is needed and only
the security deposit and the connection charges are collected.

2.2.3 If the connection needs an extension of the network (a new pole, line or transformer
capacity), the SDO issues a cost estimate to the applicant.

### 2.3 Time limits for release of supply

2.3.1 Where no network extension is needed, the connection shall be released within
{f.NEW_CONNECTION_DAYS_NO_EXTENSION} days of the receipt of a complete application.

2.3.2 Where a network extension is needed, the connection shall be released within
{f.NEW_CONNECTION_DAYS_WITH_EXTENSION} days of the payment of the estimate.

2.3.3 The meter is installed and sealed in the presence of the applicant, the initial reading is
recorded on the service connection order, and the consumer number is issued the same day.

2.3.4 If the connection is not released within these limits, the applicant may complain to the
SDO; the delay is reported in the monthly Standards of Performance return.

## 3. Security deposit

3.1 Every consumer shall keep with {ORG_SHORT} a security deposit equal to
{number_words(f.SECURITY_DEPOSIT_MONTHS)} ({f.SECURITY_DEPOSIT_MONTHS}) months of the average
expected bill.

3.2 For a new connection, the average expected bill is assessed from the sanctioned load and the
category's typical consumption under the Tariff Order. For an existing connection, it is the
average of the bills of the previous twelve months.

3.3 The deposit is reviewed once a year. An additional deposit is demanded, or the excess is
adjusted against bills, when the deposit differs from the required amount by more than ten per
cent.

3.4 Interest on the security deposit is credited once a year in the April bill at the rate
notified by the Commission.

## 4. Meter reading and billing

4.1 Meters are read every month on the route schedule of the section. The meter reader records
the reading in the TrueRead handheld with a photograph of the meter display.

4.2 Bills are raised on the actual reading. The bill shows the previous and present readings,
the units billed, the charges under the Tariff Order, arrears and the due date.

## 5. Average billing when the meter is not read

5.1 Where the meter could not be read in a month (door locked, meter defective, no display, or
not visited), the bill for that month is raised on average consumption and marked "Average".

5.2 Average consumption is the average monthly consumption of the last three months that were
billed on actual readings. For a new connection without three actual readings, it is assessed
from the sanctioned load and the category's typical consumption.

5.3 Adjustment: on the next actual reading, the units recorded since the last actual reading are
calculated and the units already billed on average are deducted. The balance is billed in that
month and the bill is marked "Adjustment". If the units billed on average were more than the
recorded units, the excess amount is credited in the bill.

5.4 Because an adjustment bill carries the consumption of more than one month, it can be
noticeably higher than a normal bill. Staff explaining such a bill to a consumer should show the
months billed on average and the units adjusted.

5.5 A meter found defective is replaced within the time set by the Standards of Performance, and
the consumer continues to be billed on average until the new meter records an actual reading.

## 6. Payment

6.1 The due date, prompt payment rebate and delayed payment surcharge are as set out in the Tariff
Order in force for the consumption month.

6.2 Payments may be made by UPI, online, at cash counters, at collection drives or by cheque.
A cheque payment counts from the date the cheque is honoured.

## 7. Disconnection for non-payment

7.1 Supply may be disconnected for non-payment only when the arrears exceed
{number_words(f.DISCONNECTION_ARREARS_MONTHS)} ({f.DISCONNECTION_ARREARS_MONTHS}) months of current
charges.

7.2 Before disconnection, a written disconnection notice of {f.DISCONNECTION_NOTICE_DAYS} clear
days is served on the consumer, by hand or by registered post, with a copy by SMS where a mobile
number is registered.

7.3 Supply shall not be disconnected on a Sunday or a public holiday, or after sunset.

7.4 Supply is reconnected within one working day of payment of the arrears and the reconnection
charge.

## 8. Theft and tampering

8.1 Tampering means any act that makes the meter record less energy than is consumed, including
bypassing the meter, breaking or interfering with the seal, using a magnet, or a direct hooking
from the line.

8.2 An inspection is made by a team authorised under the Vigilance procedure. The team records
its findings in an inspection report signed by the consumer or the consumer's representative, with
photographs; a copy is handed over on the spot.

8.3 Assessment: where theft or tampering is established, the consumer shall pay
{number_words(f.THEFT_ASSESSMENT_MULTIPLE)} ({f.THEFT_ASSESSMENT_MULTIPLE}) times the assessed
energy charge for the period of tampering, limited to {f.THEFT_ASSESSMENT_MAX_MONTHS} months.

8.4 The assessing officer issues a provisional assessment and gives the consumer
{f.THEFT_OBJECTION_DAYS} days to file objections before the final assessment order is passed. A
personal hearing is given if asked for.

## 9. Meter testing

9.1 A consumer who doubts the accuracy of the meter may apply for a test at the section office
on payment of the testing fee in the schedule of miscellaneous charges.

9.2 The meter is tested at site with a calibrated reference meter within ten working days of the
application, in the presence of the consumer. If the consumer disputes the site test, the meter
is sealed and tested at the {ORG_SHORT} meter testing laboratory.

9.3 If the meter is found to be fast or slow beyond the limits of accuracy for its class, the
bills are revised for the period of the error, not exceeding six months before the test, and the
meter is replaced. The testing fee is refunded if the meter is found faulty.

## 10. Complaints

10.1 A consumer may complain about a bill, supply or service at the section office, by calling
the call centre or through the consumer app. Every complaint gets a docket number.

10.2 A consumer not satisfied with the reply may approach the Grievance Redressal Forum of the
licensee.
"""
    return Document(
        key="supply-code",
        title=TITLE,
        collection="Commercial and Tariff",
        audience=(ALL_STAFF,),
        effective_from=EFFECTIVE,
        language="en",
        body=body.strip() + "\n",
        source="templates/supply.py",
    )
