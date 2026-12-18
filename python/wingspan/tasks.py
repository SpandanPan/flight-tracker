"""The baseline task set (synthetic: invented names, PNRs and IDs in the real email formats) and scoring.

9 booking emails to extract + 5 questions about a fixed flight history, each with a gold answer.
Success = Pydantic-valid output AND content that matches the gold answer.
"""
from __future__ import annotations

import re

from .prompts import ASK_SYSTEM, EXTRACT_SYSTEM, ask_user_prompt, extract_user_prompt

EMAILS = [{'id': 'x1-ixigo-oneway',
  'from': 'no-reply@ixigo.com',
  'date': '2026-11-15',
  'subject': 'Your Bengaluru - Kolkata flight booking is confirmed. Booking ID: IF26111500000001',
  'body': '| Booking Confirmed |\n'
          '| Hi Arjun, Thanks for booking your flight via ixigo. Please find attached your e-ticket. BENGALURU TO KOLKATA |\n'
          "| Akasa Air QP-1266 | Bengaluru BLR 21:55 WED, 02 DEC '26 Kempegowda International Airport Terminal T1 | 2h 25m | Kolkata CCU "
          "00:20 THU, 03 DEC '26 Netaji Subhash Chandra Bose Intl Airport Terminal T2 |\n"
          '| PASSENGER NAME | PNR | E-TICKET NO. | SEAT |\n'
          '| 1. Mr. Arjun Mehta , ADULT | QX7K2M | - | - |\n'
          'Happy travels! Team ixigo',
  'gold': {'is_flight_booking': True, 'pnrs': ['QX7K2M'], 'total_paid_inr': None, 'segments': [['QP 1266', 'BLR', 'CCU', '2026-12-02']]}},
 {'id': 'x2-indigo-connecting',
  'from': 'reservations@customer.goindigo.in',
  'date': '2026-12-01',
  'subject': 'Your IndiGo Itinerary - TR4N9P',
  'body': 'PNR/Booking Ref.: TR4N9P\n'
          'Status Date of Booking* Payment Status\n'
          'CONFIRMED 01Dec26 04:41:45 (UTC) Approved\n'
          'IndiGo Passenger - 1/ 1\n'
          'Mr.ArjunMehta\n'
          'Date From (Terminal) Departs Flight Number (Aircraft type) Check-in/Bag drop closes To (Terminal) Arrives Via\n'
          '14 Jan 27\tKolkata \t17:05\t6E 417\n'
          '( A320) \t 16:05\tRaipur \t18:30\n'
          '14 Jan 27\tRaipur \t19:55\t6E 979\n'
          '( A321) \t 18:55\tBengaluru (T 1) \t21:55\n'
          'Fare Summary\n'
          'Airfare Charges\tINR\t5,339.00\n'
          'Fuel Charge\tINR\t1,000.00\n'
          'Aviation Security Fee\tINR\t236.00\n'
          'GST for West Bengal\tINR\t317.00\n'
          'User Development Fee\tINR\t645.00\n'
          'Total Fare \tINR\t7,537.00',
  'gold': {'is_flight_booking': True,
           'pnrs': ['TR4N9P'],
           'total_paid_inr': 7537,
           'segments': [['6E 417', 'CCU', 'RPR', '2027-01-14'], ['6E 979', 'RPR', 'BLR', '2027-01-14']]}},
 {'id': 'x3-mmt-other-passenger',
  'from': 'noreply@makemytrip.com',
  'date': '2025-07-08',
  'subject': 'E-Ticket for Your Flight Booking ID : NF7AAA1P50805000001',
  'body': 'Hi Priya, thank you for booking with us.\n'
          'Booking Confirmed\n'
          'Bangalore - Kolkata | One way • Wed, 16 July\n'
          'Booking ID: NF7AAA1P50805000001, (Booked on 08 July, 2025)\n'
          'BOOKING DETAILS\n'
          'Bangalore - Kolkata | Wed, 16 Jul 2025 • Non stop • 2h 50m duration\n'
          'AIR INDIA EXPRESS IX-1574\n'
          'PNR | E8HHQW\n'
          'Bangalore BLR 14:30 hrs Wed, 16 Jul\n'
          'Kolkata 17:20 hrs CCU Wed, 16 Jul\n'
          'TRAVELLER | SEAT | MEAL | E-TICKET NO\n'
          'MS. PRIYA MEHTA Adult E8HHQW\n'
          'PAYMENT INFORMATION\n'
          'Total Price | ₹ 4809\n'
          'Paid by Indian Overseas Bank | ₹ 4809\n'
          'You saved ₹ 300 with MMTSENIOR coupon',
  'gold': {'is_flight_booking': True, 'pnrs': ['E8HHQW'], 'total_paid_inr': 4809, 'segments': [['IX 1574', 'BLR', 'CCU', '2025-07-16']]}},
 {'id': 'x4-smartbuy-fare-breakup',
  'from': 'donotreply@smartbuyoffers.co',
  'date': '2026-08-23',
  'subject': 'Your Flight Booking with SmartBuy is Successful - Order Reference-Number 44110000000000000001.',
  'body': 'Dear Arjun, Your flight booking via GOIBIBO is Successful!\n'
          'Booking ID: 44110000000000000001\n'
          'GOIBIBO Ref ID: GOFLDMT0000000000001\n'
          'Departure Flight\n'
          'Bangalore to Kolkata | Thu, 03 Sep 2026 | SAVER\n'
          'Akasa Air QP - 1561\n'
          'PNR Number\n'
          'BV2Q8E\n'
          'BLR 06:15 Thu, 03 Sep 2026 Kempegowda International Airport Terminal: T1\n'
          '2 h 35 min Economy\n'
          'CCU 08:50 Thu, 03 Sep 2026\n'
          'Cancellation fee starts at ₹3,999 (up to 3 days before departure)\n'
          'Mr. Arjun Mehta (Adult) | BLR-CCU | Economy | Confirmed\n'
          'Fare Summary\n'
          '| Base Fare | ₹ 5,186 |\n'
          '| Total Tax | ₹ 1276 |\n'
          '| Partner Discount | ₹ 589 |\n'
          '| GOIBIBO Convenience Fee (Non-Refundable) | ₹ 460 |\n'
          '| Total | ₹ 6,333 |\n'
          '| Paid by Cash | ₹ 6,333 |',
  'gold': {'is_flight_booking': True, 'pnrs': ['BV2Q8E'], 'total_paid_inr': 6333, 'segments': [['QP 1561', 'BLR', 'CCU', '2026-09-03']]}},
 {'id': 'x5-yatra-paid-vs-list',
  'from': 'donotreply@yatra.com',
  'date': '2026-10-05',
  'subject': 'Confirmation Email',
  'body': 'Dear Arjun Mehta, Congratulations! Your flight booking is confirmed.\n'
          'Booking Reference Number - 0510260000001\n'
          'Flight Details\n'
          'Air India Express IX - 1369\n'
          '*Guwahati* Wed, 18 Nov, 2026| 21:35 | | *Kolkata* Wed, 18 Nov, 2026 | 23:10\n'
          'Lokpriya Gopinath Bordoloi Airport, T-2 | Netaji Subhas Chandra Bose Airport , T-2\n'
          'Airline PNR * M7UVQI * Duration: 01:35 Economy Partially Refundable\n'
          'Cancellation | 0h - 2h: Non Refundable|2h - 365d: INR 4,300\n'
          'Mr Arjun Mehta (Adult) | NA | 15 kgs (Free) | M7UVQI\n'
          'Payment Details\n'
          'Total Flight Price | Rs. 5,830.00\n'
          '(-) Discount | (-)Rs. 700.00\n'
          'Online Processing Fee | Rs. 565.00\n'
          'You paid Payment Mode : CreditCard | Rs. 5,695.00',
  'gold': {'is_flight_booking': True, 'pnrs': ['M7UVQI'], 'total_paid_inr': 5695, 'segments': [['IX 1369', 'GAU', 'CCU', '2026-11-18']]}},
 {'id': 'x6-aix-direct',
  'from': 'itinerary@transaction.airindiaexpress.com',
  'date': '2026-10-23',
  'subject': 'Here’s your itinerary, Happy Skytrippin’',
  'body': 'Dear Arjun\n'
          'Your booking is confirmed!\n'
          'Itinerary generated on Fri, Oct 23 2026, 21:39 (UTC)\n'
          'Booked on Thu, Oct 15 2026, 19:52 (UTC)\n'
          'IX 1496\n'
          'Oct 25 2026\n'
          'PNR: ZQBHUT\n'
          'Operated by Air India Express\n'
          '10:20\n'
          'Oct 25 2026\n'
          'CCU, Kolkata\n'
          'Kolkata,T2\n'
          '2h 45m\n'
          '13:05\n'
          'Oct 25 2026\n'
          'BLR, Bengaluru\n'
          'Mr Arjun Mehta\n'
          '28A (CCU - BLR)\n'
          '7 kg Cabin Baggage + 15 kg Check-in Baggage\n'
          'Selected Fare:\n'
          '₹\n'
          '10,889\n'
          'View Payment Details',
  'gold': {'is_flight_booking': True, 'pnrs': ['ZQBHUT'], 'total_paid_inr': 10889, 'segments': [['IX 1496', 'CCU', 'BLR', '2026-10-25']]}},
 {'id': 'x7-indigo-schedule-change',
  'from': 'services@goindigo.in',
  'date': '2026-06-25',
  'subject': 'Your Revised IndiGo Itinerary',
  'body': 'Dear 6E customer,\n'
          'We apologize to inform you that your flight for PNR-VQM3HK, is affected due to operational reasons. Your itinerary revised '
          'flight details are 6E-2356/ 837, on 28 Jun, SXR-DEL(T1)/DEL-BLR(T1) 1115-1435 /1700-1955 .\n'
          'We request you to accept the alternate or choose alternate available flight.',
  'gold': {'is_flight_booking': True,
           'pnrs': ['VQM3HK'],
           'total_paid_inr': None,
           'segments': [['6E 2356', 'SXR', 'DEL', '2026-06-28'], ['6E 837', 'DEL', 'BLR', '2026-06-28']]}},
 {'id': 'x8-hotel-negative',
  'from': 'noreply@makemytrip.com',
  'date': '2026-12-10',
  'subject': 'Your Booking Confirmation Voucher for Hill Fort Retreat',
  'body': 'Dear Arjun, your hotel booking is confirmed.\n'
          'Booking ID: NH7000000000001\n'
          'Hill Fort Retreat, Darjeeling\n'
          'Check-in: Sun, 27 Dec 2026, 12 PM | Check-out: Wed, 30 Dec 2026, 11 AM\n'
          '1 Room · 2 Adults\n'
          'Total Amount Paid: ₹ 8,400\n'
          'The property is 2 km from Bagdogra (IXB) airport road.',
  'gold': {'is_flight_booking': False, 'pnrs': [], 'total_paid_inr': None, 'segments': []}},
 {'id': 'x9-roundtrip-two-pnrs',
  'from': 'no-reply@cleartrip.com',
  'date': '2026-12-12',
  'subject': 'Your trip is confirmed - Trip ID 261212000001',
  'body': 'Hi Arjun, your round trip is booked.\n'
          'Trip ID: 261212000001\n'
          'ONWARD · Sun, 10 Jan 2027\n'
          'IndiGo 6E 2134 · Bengaluru (BLR) 07:10 → New Delhi (DEL) 10:00 · Airline PNR: H3KD9W\n'
          'RETURN · Wed, 13 Jan 2027\n'
          'Air India AI 2805 · New Delhi (DEL) 19:30 → Bengaluru (BLR) 22:20 · Airline PNR: P9LMX2\n'
          'Traveller: Mr Arjun Mehta\n'
          'Fare: ₹ 13,620 + Convenience fee ₹ 630\n'
          'Total paid: ₹ 14,250',
  'gold': {'is_flight_booking': True,
           'pnrs': ['H3KD9W', 'P9LMX2'],
           'total_paid_inr': 14250,
           'segments': [['6E 2134', 'BLR', 'DEL', '2027-01-10'], ['AI 2805', 'DEL', 'BLR', '2027-01-13']]}}]

QA_BOOKINGS = [{'date': '2026-01-27',
  'status': 'confirmed',
  'platform': 'ixigo',
  'airline': 'IndiGo',
  'pnr': 'AA1A11',
  'net_paid_inr': 6120,
  'refund_inr': 0,
  'segments': [{'flight': '6E 6505', 'from': 'BLR', 'to': 'CCU', 'date': '2026-01-27', 'km': 1547}]},
 {'date': '2026-03-14',
  'status': 'confirmed',
  'platform': 'SmartBuy · Goibibo',
  'airline': 'Akasa Air',
  'pnr': 'BB2B22',
  'net_paid_inr': 5480,
  'refund_inr': 0,
  'segments': [{'flight': 'QP 1424', 'from': 'BLR', 'to': 'CCU', 'date': '2026-03-14', 'km': 1547}]},
 {'date': '2026-06-21',
  'status': 'confirmed',
  'platform': 'Yatra',
  'airline': 'IndiGo',
  'pnr': 'CC3C33',
  'net_paid_inr': 9800,
  'refund_inr': 0,
  'segments': [{'flight': '6E 6201', 'from': 'BLR', 'to': 'SXR', 'date': '2026-06-21', 'km': 2330}]},
 {'date': '2026-06-28',
  'status': 'confirmed',
  'platform': 'Yatra',
  'airline': 'IndiGo',
  'pnr': 'DD4D44',
  'net_paid_inr': 11200,
  'refund_inr': 0,
  'segments': [{'flight': '6E 2356', 'from': 'SXR', 'to': 'IXJ', 'date': '2026-06-28', 'km': 144},
               {'flight': '6E 2356', 'from': 'IXJ', 'to': 'DEL', 'date': '2026-06-28', 'km': 508},
               {'flight': '6E 837', 'from': 'DEL', 'to': 'BLR', 'date': '2026-06-28', 'km': 1709}]},
 {'date': '2026-08-23',
  'status': 'confirmed',
  'platform': 'IndiGo',
  'airline': 'IndiGo',
  'pnr': 'EE5E55',
  'net_paid_inr': 7537,
  'refund_inr': 0,
  'segments': [{'flight': '6E 417', 'from': 'CCU', 'to': 'RPR', 'date': '2026-08-23', 'km': 711},
               {'flight': '6E 979', 'from': 'RPR', 'to': 'BLR', 'date': '2026-08-23', 'km': 985}]},
 {'date': '2026-08-30',
  'status': 'cancelled',
  'platform': 'SmartBuy · Goibibo',
  'airline': 'Akasa Air',
  'pnr': 'JJ9J99',
  'net_paid_inr': 5408,
  'refund_inr': 1139,
  'segments': [{'flight': 'QP 1561', 'from': 'BLR', 'to': 'CCU', 'date': '2026-08-30', 'km': 1547}]},
 {'date': '2026-09-03',
  'status': 'confirmed',
  'platform': 'SmartBuy · Goibibo',
  'airline': 'Akasa Air',
  'pnr': 'FF6F66',
  'net_paid_inr': 6333,
  'refund_inr': 0,
  'segments': [{'flight': 'QP 1561', 'from': 'BLR', 'to': 'CCU', 'date': '2026-09-03', 'km': 1547}]},
 {'date': '2026-10-25',
  'status': 'confirmed',
  'platform': 'Air India Express',
  'airline': 'Air India Express',
  'pnr': 'GG7G77',
  'net_paid_inr': 10889,
  'refund_inr': 0,
  'segments': [{'flight': 'IX 1496', 'from': 'CCU', 'to': 'BLR', 'date': '2026-10-25', 'km': 1547}]},
 {'date': '2026-11-18',
  'status': 'confirmed',
  'platform': 'Yatra',
  'airline': 'Air India Express',
  'pnr': 'HH8H88',
  'net_paid_inr': 5695,
  'refund_inr': 0,
  'segments': [{'flight': 'IX 1369', 'from': 'GAU', 'to': 'CCU', 'date': '2026-11-18', 'km': 498}]}]

_live = [b for b in QA_BOOKINGS if b["status"] != "cancelled"]
QUESTIONS = [
    {"id": "q1-total-spend", "q": "What is my total spend across all bookings, including money lost on cancellations?", "unit": "INR",
     "gold": sum(b["net_paid_inr"] for b in QA_BOOKINGS)},
    {"id": "q2-indigo-flights", "q": "How many flights did I actually fly on IndiGo?", "unit": "flights",
     "gold": sum(len(b["segments"]) for b in _live if b["airline"] == "IndiGo")},
    {"id": "q3-top-route", "q": "Which route did I fly most often? Give it as ORIGIN-DEST.", "unit": "route", "gold": "BLR-CCU"},
    {"id": "q4-yatra-spend", "q": "How much did I spend in total on bookings made through Yatra?", "unit": "INR",
     "gold": sum(b["net_paid_inr"] for b in QA_BOOKINGS if b["platform"] == "Yatra")},
    {"id": "q5-airline-km", "q": "With which airline did I fly the most kilometres?", "unit": "airline", "gold": "IndiGo"},
]

TASKS = (
    [{"id": e["id"], "kind": "extract", "schema": "booking", "system": EXTRACT_SYSTEM, "user": extract_user_prompt(e), "gold": e["gold"]} for e in EMAILS]
    + [{"id": q["id"], "kind": "ask", "schema": "answer", "system": ASK_SYSTEM, "user": ask_user_prompt(QA_BOOKINGS, q["q"]), "gold": q["gold"], "question": q["q"]} for q in QUESTIONS]
)


def _norm_flight(f) -> str:
    s = re.sub(r"[^A-Z0-9]", "", str(f or "").upper())
    return re.sub(r"^([A-Z0-9]{2})0*", r"\1 ", s)


def score(task: dict, data) -> tuple[bool, list]:
    if data is None:
        return False, ["no valid output"]
    g, fails = task["gold"], []
    if task["kind"] == "extract":
        if data["is_flight_booking"] != g["is_flight_booking"]:
            fails.append(f"is_flight_booking={data['is_flight_booking']}")
        got = {f"{_norm_flight(s['flight'])}|{s['from']}|{s['to']}|{s['date']}" for s in data["segments"]}
        want = {f"{_norm_flight(s[0])}|{s[1]}|{s[2]}|{s[3]}" for s in g["segments"]}
        if want - got:
            fails.append(f"missing segments {', '.join(sorted(want - got))}")
        if got - want:
            fails.append(f"extra segments {', '.join(sorted(got - want))}")
        if sorted(set(data["pnrs"])) != sorted(g["pnrs"]):
            fails.append(f"pnrs {','.join(sorted(set(data['pnrs']))) or 'none'} ≠ {','.join(sorted(g['pnrs'])) or 'none'}")
        a, b = data["total_paid_inr"], g["total_paid_inr"]
        if not ((a is None and b is None) or (a is not None and b is not None and abs(a - b) <= 1)):
            fails.append(f"total {a} ≠ {b}")
        return not fails, fails
    v = data["value"]
    if isinstance(g, (int, float)):
        try:
            n = v if isinstance(v, (int, float)) else float(re.sub(r"[^\d.\-]", "", str(v)))
            ok = abs(n - g) <= max(1, abs(g) * 0.005)
        except ValueError:
            ok = False
    else:
        clean = lambda s: re.sub(r"[^A-Z0-9]", "", str(s or "").upper())  # noqa: E731
        ok = clean(v) == clean(g) or clean(g) in clean(v)
    return ok, [] if ok else [f"value {v!r} ≠ {g!r}"]
