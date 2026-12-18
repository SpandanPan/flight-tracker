// Airport + airline reference data used by the parser and the route map.
// [IATA]: [display city, lat, lon, ...aliases (lower-case city names seen in emails)]
(function (root) {
  const AIRPORTS = {
    // ---- India ----
    BLR: ["Bengaluru", 13.199, 77.706, "bengaluru", "bangalore"],
    CCU: ["Kolkata", 22.654, 88.447, "kolkata", "calcutta"],
    DEL: ["Delhi", 28.556, 77.100, "delhi", "new delhi"],
    BOM: ["Mumbai", 19.089, 72.868, "mumbai", "bombay"],
    NMI: ["Navi Mumbai", 18.990, 73.070, "navi mumbai"],
    MAA: ["Chennai", 12.994, 80.171, "chennai", "madras"],
    HYD: ["Hyderabad", 17.240, 78.429, "hyderabad"],
    PNQ: ["Pune", 18.582, 73.920, "pune"],
    GOI: ["Goa (Dabolim)", 15.381, 73.831, "goa", "dabolim", "goa dabolim"],
    GOX: ["Goa (Mopa)", 15.744, 73.861, "mopa", "goa mopa", "north goa"],
    AMD: ["Ahmedabad", 23.077, 72.635, "ahmedabad"],
    COK: ["Kochi", 10.152, 76.402, "kochi", "cochin"],
    TRV: ["Thiruvananthapuram", 8.482, 76.920, "thiruvananthapuram", "trivandrum"],
    CCJ: ["Kozhikode", 11.137, 75.955, "kozhikode", "calicut"],
    CNN: ["Kannur", 11.918, 75.547, "kannur"],
    IXE: ["Mangaluru", 12.961, 74.890, "mangaluru", "mangalore"],
    CJB: ["Coimbatore", 11.030, 77.043, "coimbatore"],
    IXM: ["Madurai", 9.835, 78.093, "madurai"],
    TRZ: ["Tiruchirappalli", 10.765, 78.710, "tiruchirappalli", "trichy"],
    VTZ: ["Visakhapatnam", 17.721, 83.224, "visakhapatnam", "vizag"],
    VGA: ["Vijayawada", 16.530, 80.797, "vijayawada"],
    TIR: ["Tirupati", 13.632, 79.543, "tirupati"],
    RJA: ["Rajahmundry", 17.110, 81.818, "rajahmundry"],
    BBI: ["Bhubaneswar", 20.244, 85.818, "bhubaneswar"],
    IXR: ["Ranchi", 23.314, 85.322, "ranchi"],
    PAT: ["Patna", 25.591, 85.088, "patna"],
    GAY: ["Gaya", 24.744, 84.951, "gaya"],
    DBR: ["Darbhanga", 26.193, 85.917, "darbhanga"],
    IXB: ["Bagdogra", 26.681, 88.328, "bagdogra", "siliguri"],
    PYG: ["Pakyong", 27.227, 88.588, "pakyong", "gangtok"],
    GAU: ["Guwahati", 26.106, 91.586, "guwahati"],
    DIB: ["Dibrugarh", 27.484, 95.017, "dibrugarh"],
    JRH: ["Jorhat", 26.731, 94.175, "jorhat"],
    IXS: ["Silchar", 24.913, 92.979, "silchar"],
    IMF: ["Imphal", 24.760, 93.897, "imphal"],
    IXA: ["Agartala", 23.887, 91.240, "agartala"],
    AJL: ["Aizawl", 23.840, 92.620, "aizawl"],
    DMU: ["Dimapur", 25.884, 93.771, "dimapur"],
    SHL: ["Shillong", 25.704, 91.979, "shillong"],
    RPR: ["Raipur", 21.180, 81.739, "raipur"],
    NAG: ["Nagpur", 21.092, 79.047, "nagpur"],
    IDR: ["Indore", 22.722, 75.801, "indore"],
    BHO: ["Bhopal", 23.288, 77.337, "bhopal"],
    JLR: ["Jabalpur", 23.178, 80.052, "jabalpur"],
    GWL: ["Gwalior", 26.293, 78.228, "gwalior"],
    LKO: ["Lucknow", 26.761, 80.889, "lucknow"],
    VNS: ["Varanasi", 25.452, 82.859, "varanasi", "banaras"],
    KNU: ["Kanpur", 26.404, 80.410, "kanpur"],
    IXD: ["Prayagraj", 25.440, 81.734, "prayagraj", "allahabad"],
    GOP: ["Gorakhpur", 26.740, 83.450, "gorakhpur"],
    AYJ: ["Ayodhya", 26.751, 82.153, "ayodhya"],
    JAI: ["Jaipur", 26.824, 75.812, "jaipur"],
    UDR: ["Udaipur", 24.618, 73.896, "udaipur"],
    JDH: ["Jodhpur", 26.251, 73.049, "jodhpur"],
    IXC: ["Chandigarh", 30.673, 76.788, "chandigarh"],
    ATQ: ["Amritsar", 31.710, 74.797, "amritsar"],
    SXR: ["Srinagar", 33.987, 74.774, "srinagar"],
    IXJ: ["Jammu", 32.689, 74.837, "jammu"],
    IXL: ["Leh", 34.136, 77.546, "leh", "leh ladakh"],
    DED: ["Dehradun", 30.190, 78.180, "dehradun"],
    KUU: ["Kullu", 31.877, 77.154, "kullu", "bhuntar"],
    DHM: ["Dharamshala", 32.165, 76.263, "dharamshala", "kangra"],
    STV: ["Surat", 21.114, 72.742, "surat"],
    BDQ: ["Vadodara", 22.336, 73.226, "vadodara", "baroda"],
    RAJ: ["Rajkot", 22.309, 70.779, "rajkot"],
    BHJ: ["Bhuj", 23.288, 69.670, "bhuj"],
    IXU: ["Aurangabad", 19.863, 75.398, "aurangabad", "chhatrapati sambhajinagar"],
    SAG: ["Shirdi", 19.689, 74.379, "shirdi"],
    KLH: ["Kolhapur", 16.665, 74.289, "kolhapur"],
    HBX: ["Hubballi", 15.362, 75.085, "hubballi", "hubli"],
    IXG: ["Belagavi", 15.859, 74.618, "belagavi", "belgaum"],
    MYQ: ["Mysuru", 12.230, 76.656, "mysuru", "mysore"],
    IXZ: ["Port Blair", 11.641, 92.730, "port blair", "sri vijaya puram"],
    AGX: ["Agatti", 10.824, 72.176, "agatti"],
    // ---- International ----
    DXB: ["Dubai", 25.253, 55.364, "dubai"],
    AUH: ["Abu Dhabi", 24.433, 54.651, "abu dhabi"],
    SHJ: ["Sharjah", 25.329, 55.517, "sharjah"],
    DOH: ["Doha", 25.273, 51.608, "doha"],
    MCT: ["Muscat", 23.593, 58.284, "muscat"],
    BAH: ["Bahrain", 26.271, 50.634, "bahrain"],
    KWI: ["Kuwait", 29.227, 47.969, "kuwait"],
    RUH: ["Riyadh", 24.958, 46.699, "riyadh"],
    JED: ["Jeddah", 21.680, 39.157, "jeddah"],
    SIN: ["Singapore", 1.364, 103.991, "singapore"],
    KUL: ["Kuala Lumpur", 2.746, 101.710, "kuala lumpur"],
    BKK: ["Bangkok", 13.690, 100.750, "bangkok", "bangkok suvarnabhumi"],
    DMK: ["Bangkok (Don Mueang)", 13.913, 100.607, "don mueang"],
    HKT: ["Phuket", 8.113, 98.317, "phuket"],
    DPS: ["Bali", -8.748, 115.167, "bali", "denpasar"],
    SGN: ["Ho Chi Minh City", 10.819, 106.652, "ho chi minh city", "saigon"],
    HAN: ["Hanoi", 21.221, 105.807, "hanoi"],
    DAD: ["Da Nang", 16.044, 108.199, "da nang"],
    HKG: ["Hong Kong", 22.308, 113.918, "hong kong"],
    NRT: ["Tokyo (Narita)", 35.772, 140.393, "narita"],
    HND: ["Tokyo (Haneda)", 35.549, 139.780, "tokyo", "haneda"],
    ICN: ["Seoul", 37.460, 126.441, "seoul", "incheon"],
    CMB: ["Colombo", 7.181, 79.884, "colombo"],
    MLE: ["Malé", 4.192, 73.529, "malé"],
    KTM: ["Kathmandu", 27.697, 85.359, "kathmandu"],
    PBH: ["Paro", 27.403, 89.425, "paro"],
    DAC: ["Dhaka", 23.843, 90.398, "dhaka"],
    IST: ["Istanbul", 41.275, 28.752, "istanbul"],
    LHR: ["London (Heathrow)", 51.470, -0.454, "london", "heathrow"],
    LGW: ["London (Gatwick)", 51.148, -0.190, "gatwick"],
    CDG: ["Paris", 49.010, 2.548, "paris"],
    FRA: ["Frankfurt", 50.038, 8.562, "frankfurt"],
    MUC: ["Munich", 48.354, 11.786, "munich"],
    AMS: ["Amsterdam", 52.310, 4.768, "amsterdam"],
    ZRH: ["Zurich", 47.458, 8.548, "zurich"],
    FCO: ["Rome", 41.800, 12.239, "rome"],
    MAD: ["Madrid", 40.472, -3.561, "madrid"],
    BCN: ["Barcelona", 41.297, 2.078, "barcelona"],
    VIE: ["Vienna", 48.110, 16.570, "vienna"],
    HEL: ["Helsinki", 60.317, 24.963, "helsinki"],
    JFK: ["New York (JFK)", 40.641, -73.778, "new york"],
    EWR: ["Newark", 40.690, -74.174, "newark"],
    ORD: ["Chicago", 41.974, -87.907, "chicago"],
    SFO: ["San Francisco", 37.621, -122.379, "san francisco"],
    LAX: ["Los Angeles", 33.942, -118.408, "los angeles"],
    SEA: ["Seattle", 47.450, -122.309, "seattle"],
    IAD: ["Washington DC", 38.953, -77.456, "washington"],
    YYZ: ["Toronto", 43.677, -79.625, "toronto"],
    YVR: ["Vancouver", 49.195, -123.178, "vancouver"],
    SYD: ["Sydney", -33.940, 151.175, "sydney"],
    MEL: ["Melbourne", -37.669, 144.841, "melbourne"],
    PER: ["Perth", -31.940, 115.967, "perth"],
    AKL: ["Auckland", -37.008, 174.785, "auckland"],
    NBO: ["Nairobi", -1.319, 36.928, "nairobi"],
    JNB: ["Johannesburg", -26.139, 28.246, "johannesburg"],
    CAI: ["Cairo", 30.122, 31.406, "cairo"],
  };

  // Two-letter airline designators -> display name
  const AIRLINES = {
    "6E": "IndiGo", AI: "Air India", IX: "Air India Express", QP: "Akasa Air",
    SG: "SpiceJet", UK: "Vistara", I5: "AIX Connect", G8: "Go First",
    "9I": "Alliance Air", S5: "Star Air", "2T": "TruJet", OG: "Fly91",
    EK: "Emirates", QR: "Qatar Airways", EY: "Etihad", FZ: "flydubai",
    G9: "Air Arabia", WY: "Oman Air", GF: "Gulf Air", SV: "Saudia",
    SQ: "Singapore Airlines", TR: "Scoot", MH: "Malaysia Airlines", AK: "AirAsia",
    D7: "AirAsia X", FD: "Thai AirAsia", TG: "Thai Airways", VJ: "VietJet",
    VN: "Vietnam Airlines", CX: "Cathay Pacific", JL: "Japan Airlines", NH: "ANA",
    KE: "Korean Air", UL: "SriLankan", "8M": "Myanmar Airways", KB: "Druk Air",
    BG: "Biman", RA: "Nepal Airlines", TK: "Turkish Airlines", BA: "British Airways",
    VS: "Virgin Atlantic", LH: "Lufthansa", LX: "SWISS", AF: "Air France",
    KL: "KLM", AY: "Finnair", OS: "Austrian", UA: "United", AA: "American",
    DL: "Delta", AC: "Air Canada", QF: "Qantas", ET: "Ethiopian", KQ: "Kenya Airways",
  };

  // Lower-case alias -> IATA
  const CITY_TO_IATA = {};
  for (const [code, rec] of Object.entries(AIRPORTS)) {
    for (const alias of rec.slice(3)) if (!CITY_TO_IATA[alias]) CITY_TO_IATA[alias] = code;
  }

  function airportInfo(code) {
    const r = AIRPORTS[code];
    return r ? { code, city: r[0], lat: r[1], lon: r[2] } : { code, city: code, lat: null, lon: null };
  }

  function haversineKm(a, b) {
    const A = AIRPORTS[a], B = AIRPORTS[b];
    if (!A || !B) return 0;
    const toR = (d) => (d * Math.PI) / 180;
    const dLat = toR(B[1] - A[1]), dLon = toR(B[2] - A[2]);
    const h = Math.sin(dLat / 2) ** 2 + Math.cos(toR(A[1])) * Math.cos(toR(B[1])) * Math.sin(dLon / 2) ** 2;
    return Math.round(2 * 6371 * Math.asin(Math.sqrt(h)));
  }

  const api = { AIRPORTS, AIRLINES, CITY_TO_IATA, airportInfo, haversineKm };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.FT_AIRPORTS = api;
})(typeof self !== "undefined" ? self : this);
