# usi-geo

HERE Maps client for USI Tracker: geocoding, places browse and static map URLs.
The API key is injected through the constructor; the package reads no environment or config.

    from usi_geo import HereMapsService
    HereMapsService(api_key).geocode_address("Warszawa, Marszalkowska 1")
