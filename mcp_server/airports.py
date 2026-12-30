"""The airports this demo knows: code -> (city, latitude, longitude). Same list the agent's route_distance tool uses."""
from problems import ToolProblem

AIRPORTS = {
    "BLR": ("Bengaluru", 13.1979, 77.7063), "CCU": ("Kolkata", 22.6547, 88.4467), "DEL": ("Delhi", 28.5562, 77.1000),
    "BOM": ("Mumbai", 19.0896, 72.8656), "MAA": ("Chennai", 12.9941, 80.1709), "HYD": ("Hyderabad", 17.2403, 78.4294),
    "SXR": ("Srinagar", 33.9871, 74.7742), "IXJ": ("Jammu", 32.6891, 74.8374), "RPR": ("Raipur", 21.1804, 81.7388),
    "GAU": ("Guwahati", 26.1061, 91.5859), "PNQ": ("Pune", 18.5821, 73.9197), "GOI": ("Goa", 15.3808, 73.8314),
    "AMD": ("Ahmedabad", 23.0772, 72.6347), "COK": ("Kochi", 10.1520, 76.4019), "LKO": ("Lucknow", 26.7606, 80.8893),
    "PAT": ("Patna", 25.5913, 85.0880), "BBI": ("Bhubaneswar", 20.2444, 85.8178), "IXB": ("Bagdogra", 26.6812, 88.3286),
    "JAI": ("Jaipur", 26.8242, 75.8122), "ATQ": ("Amritsar", 31.7096, 74.7973), "IXC": ("Chandigarh", 30.6735, 76.7885),
    "TRV": ("Thiruvananthapuram", 8.4821, 76.9201), "VTZ": ("Visakhapatnam", 17.7212, 83.2245),
    "NAG": ("Nagpur", 21.0922, 79.0472), "IXR": ("Ranchi", 23.3143, 85.3217), "IMF": ("Imphal", 24.7600, 93.8967),
    "IXL": ("Leh", 34.1359, 77.5465),
}


def check_airport(code: str, field: str = "airport") -> str:
    """Return the cleaned-up 3-letter code, or raise an error that lists the valid ones."""
    clean = (code or "").strip().upper()
    if clean not in AIRPORTS:
        raise ToolProblem(
            f"Unknown {field} code {code!r}. Use a 3-letter IATA code from this list: {', '.join(sorted(AIRPORTS))}. "
            "If the user named a city, pick the matching code from the list; if the airport is not in the list, tell the user it is not supported."
        )
    return clean
