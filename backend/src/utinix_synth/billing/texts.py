"""Free text for complaints and service-desk tickets.

Complaint texts follow the consumer's language (Odia, Hindi; English for everyone else). Some
consumers type their Aadhaar or phone number into the text (EX-19); the ``api`` view masks them.
Ticket texts are technical and carry no personal data.
"""

from __future__ import annotations

COMPLAINT_TYPES: tuple[str, ...] = (
    "no_supply",
    "low_voltage",
    "bill_dispute",
    "meter_fault",
    "new_connection_delay",
    "streetlight",
    "theft_report",
    "transformer_fault",
)

COMPLAINT_TYPE_TEXT: dict[str, str] = {
    "no_supply": "No supply",
    "low_voltage": "Low voltage",
    "bill_dispute": "Bill dispute",
    "meter_fault": "Meter fault",
    "new_connection_delay": "New connection delay",
    "streetlight": "Streetlight",
    "theft_report": "Theft report",
    "transformer_fault": "Transformer fault",
}

_EN: dict[str, tuple[str, ...]] = {
    "no_supply": (
        "No power supply in our area since morning. Please restore at the earliest.",
        "Power cut at our house since last night; the neighbours are also affected.",
        "Supply has been off for more than four hours. Nobody answers at the section office.",
    ),
    "low_voltage": (
        "Very low voltage in the evening; the fan and the pump do not run.",
        "Voltage fluctuating badly and lights are dim since last week.",
    ),
    "bill_dispute": (
        "My bill this month is much higher than usual. The meter reading looks wrong.",
        "Billed on average although the meter is working. Please revise the bill.",
        "Payment made last month is not shown in this bill.",
    ),
    "meter_fault": (
        "The meter display has been blank for a few days.",
        "The meter runs fast even when everything is switched off.",
    ),
    "new_connection_delay": (
        "Applied for a new connection weeks ago and paid the charges; still no connection.",
        "Estimate paid but the line has not been extended to my house yet.",
    ),
    "streetlight": (
        "The street light near our lane has not worked for a week.",
        "Street lights on the main road stay on during the day.",
    ),
    "theft_report": (
        "Someone is drawing power with a hook from the LT line near the market.",
        "A shop near the bus stand seems to bypass its meter at night.",
    ),
    "transformer_fault": (
        "The transformer in our area made a loud noise and the supply went off.",
        "The transformer is leaking oil and sparking. Please send someone urgently.",
    ),
}

_OR: dict[str, tuple[str, ...]] = {
    "no_supply": ("ଆମ ଅଞ୍ଚଳରେ ସକାଳୁ ବିଦ୍ୟୁତ ଯୋଗାଣ ନାହିଁ। ଶୀଘ୍ର ଠିକ କରନ୍ତୁ।",),
    "low_voltage": ("ସନ୍ଧ୍ୟାରେ ଭୋଲଟେଜ ବହୁତ କମ୍, ପଙ୍ଖା ଚାଲୁନାହିଁ।",),
    "bill_dispute": ("ଏହି ମାସର ବିଲ୍ ବହୁତ ଅଧିକ ଆସିଛି। ମିଟର ରିଡିଂ ଭୁଲ ଲାଗୁଛି, ଯାଞ୍ଚ କରନ୍ତୁ।",),
    "meter_fault": ("ମିଟରର ଡିସପ୍ଲେ କିଛି ଦିନ ହେଲା ବନ୍ଦ ଅଛି।",),
    "new_connection_delay": ("ନୂଆ ସଂଯୋଗ ପାଇଁ ଆବେଦନ କରି ଅନେକ ଦିନ ହେଲାଣି, ଏପର୍ଯ୍ୟନ୍ତ ସଂଯୋଗ ମିଳିନାହିଁ।",),
    "streetlight": ("ଆମ ଗଳିର ଷ୍ଟ୍ରିଟ ଲାଇଟ ଏକ ସପ୍ତାହ ହେଲା ଜଳୁନାହିଁ।",),
    "theft_report": ("ବଜାର ପାଖରେ କେହି ହୁକ୍ ଲଗାଇ ବିଦ୍ୟୁତ ଚୋରି କରୁଛନ୍ତି।",),
    "transformer_fault": ("ଆମ ଅଞ୍ଚଳର ଟ୍ରାନ୍ସଫର୍ମରରୁ ଜୋରରେ ଶବ୍ଦ ହେଲା ଏବଂ ବିଦ୍ୟୁତ ଚାଲିଗଲା।",),
}

_HI: dict[str, tuple[str, ...]] = {
    "no_supply": ("हमारे इलाके में सुबह से बिजली नहीं है। कृपया जल्दी ठीक करें।",),
    "low_voltage": ("शाम को वोल्टेज बहुत कम रहता है, पंखा और मोटर नहीं चलते।",),
    "bill_dispute": ("इस महीने का बिल बहुत ज्यादा आया है। मीटर रीडिंग गलत लगती है।",),
    "meter_fault": ("मीटर का डिस्प्ले कुछ दिनों से बंद है।",),
    "new_connection_delay": ("नए कनेक्शन के लिए आवेदन किए कई दिन हो गए, अभी तक कनेक्शन नहीं मिला।",),
    "streetlight": ("हमारी गली की स्ट्रीट लाइट एक हफ्ते से खराब है।",),
    "theft_report": ("बाजार के पास कोई तार में हुक लगाकर बिजली चोरी कर रहा है।",),
    "transformer_fault": ("हमारे इलाके का ट्रांसफार्मर तेज आवाज के साथ खराब हो गया, बिजली चली गई।",),
}

COMPLAINT_TEXT: dict[str, dict[str, tuple[str, ...]]] = {"en": _EN, "or": _OR, "hi": _HI}

# What a consumer sometimes adds: (phone only, Aadhaar and phone), per language.
PII_SUFFIX: dict[str, tuple[str, str]] = {
    "en": (" Please call me on {phone}.", " My Aadhaar number is {aadhaar} and mobile {phone}."),
    "or": (" ମୋତେ {phone} ରେ ଫୋନ କରନ୍ତୁ।", " ମୋର ଆଧାର ନମ୍ବର {aadhaar}, ମୋବାଇଲ {phone}।"),
    "hi": (" मुझे {phone} पर फोन करें।", " मेरा आधार नंबर {aadhaar} है और मोबाइल {phone} है।"),
}


def complaint_language(consumer_language: str) -> str:
    """Odia and Hindi speakers write in their language; everyone else writes in English."""
    return consumer_language if consumer_language in COMPLAINT_TEXT else "en"


TICKET_CATEGORIES: tuple[str, ...] = (
    "handheld",
    "vpn",
    "email",
    "printer",
    "billing_app",
    "network",
)

# Title and description pairs by category.
TICKET_TEXT: dict[str, tuple[tuple[str, str], ...]] = {
    "handheld": (
        ("Handheld not syncing readings", "Readings stay in the outbox after the route is done."),
        ("Handheld camera not focusing", "Meter photos come out blurred; OCR rejects them."),
        ("Handheld battery drains fast", "Battery lasts about two hours on the route."),
        ("Bill printer not pairing with handheld", "Bluetooth printer is not found by the app."),
    ),
    "vpn": (
        ("VPN not connecting from section office", "VPN client fails at authentication."),
        ("VPN disconnects every few minutes", "Session drops while posting payments."),
    ),
    "email": (
        ("Mailbox full, cannot send", "Mailbox quota exceeded warning; outgoing mail stuck."),
        ("Not receiving external email", "Mails from vendors are not arriving since yesterday."),
        ("Mail client asks for password repeatedly", "Prompt appears every few minutes."),
    ),
    "printer": (
        ("Printer in billing section jammed", "Paper jam error even after clearing the tray."),
        ("Network printer offline", "Printer shows offline on all desktops in the office."),
        ("Toner replacement needed", "Prints are faint; toner low warning."),
    ),
    "billing_app": (
        ("Billing app slow during bill generation", "Bill run screen takes minutes to load."),
        ("Error while posting payment", "Counter payment posting fails with a timeout."),
        ("Cannot reprint duplicate bill", "Duplicate bill option is greyed out."),
    ),
    "network": (
        ("Internet down at section office", "No connectivity since morning; router lights red."),
        ("LAN port not working", "Desktop gets no IP address from the wall port."),
        ("Wi-Fi not reachable in sub-division office", "Access point not visible."),
    ),
}

WORK_NOTES: dict[str, tuple[str, ...]] = {
    "assigned": ("Assigned to field IT support.", "Picked up from the queue."),
    "in_progress": (
        "Called the user and collected details.",
        "Remote session taken; issue reproduced.",
        "Checked logs on the device and the server.",
    ),
    "awaiting_approval": ("Change needs approval from Manager (IT) under the access policy.",),
    "resolved": (
        "Applied the fix; the user confirmed it works.",
        "Replaced the faulty part; tested with the user.",
        "Configuration corrected and verified.",
    ),
}
