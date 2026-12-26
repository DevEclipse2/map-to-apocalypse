"""
osm_whitelist.py
Categorized OpenStreetMap tag whitelist for a monochrome Pip-Boy vector/SQLite map
running on a Raspberry Pi Zero 2 W (Hong Kong extract).

Derived strictly from all_osm_keys.txt.
Excludes Chinese/Zh tags (:zh, zh-, exact zh), QA/import tags, micro-accessibility
metadata, granular address duplicates, and construction noise.


this was made with ai but i genuinely cant be fucked to go through this manually
theres like 6500 entries

i am going to comb through this

"""

CORE_GEOMETRY: set[str] = {
    "highway",
    "footway",
    "cycleway",
    "path",
    "steps",
    "service",
    "tracktype",
    "bridge",
    "tunnel",
    "viaduct",
    "layer",
    "level",
    "location",
    "area",
    "area:highway",
    "building",
    "building:part",
    "building:levels",
    "building:min_level",
    "building:use",
    "building:height",
    "building:levels:underground",
    "height",
    "min_height",
    "natural",
    "water",
    "waterway",
    "coastline",
    "wetland",
    "landuse",
    "landcover",
    "landform",
    "peak",
    "ridge",
    "saddle",
    "cliff",
    "mountain_pass",
    "railway",
    "embankment",
    "cutting",
    "barrier",
    "wall",
    "retaining_wall",
    "fence",
    "man_made",
    "pier",
    "breakwater",
    "dam",
    "boundary",
    "admin_level",
}

TRANSIT_FAST_TRAVEL: set[str] = {
    "public_transport",
    "station",
    "bus",
    "bus_stop",
    "train",
    "light_rail",
    "subway",
    "subway_entrance",
    "tram",
    "tram_stop",
    "ferry",
    "minibus",
    "share_taxi",
    "taxi",
    "aerialway",
    "funicular",
    "gondola",
    "route",
    "route_ref",
    "route_master",
    "network",
    "network:en",
    "operator",
    "operator:en",
    "platform",
    "platforms",
    "platform:ref",
    "platform:official_ref",
    "station:ref",
    "exit",
    "entrance",
    "stop",
    "ref:hkbus",
    "ref:kmb",
    "ref:ctb",
    "ref:lwb",
    "ref:nlb",
    "ref:nwfb",
    "ref:HK:CTB",
    "ref:HK:KMB",
    "ref:HK:ctb",
    "station:ref:kmb",
    "station:ref:ctb",
    "station:ref:HK:CTB",
    "station:ref:HK:ctb",
    "bus_stop:ref",
    "bus_stop:ref:kmb",
    "bus_stop:ref:ctb",
    "bus_stop:ref:HK:CTB",
    "bus_stop:ref:HK:ctb",
    "route_ref:kmb",
    "route_ref:ctb",
    "route_ref:KMB",
    "route_ref:CtB",
    "route_ref:LWB",
    "route_ref:NWFB",
    "route_ref:nwfb",
    "direction:ref",
    "direction:ref:en",
    "junction:ref",
    "motorway_junction",
    "motorway_junction:ref",
    "tunnel:ref",
    "bridge:ref",
}

POIS_LOCALES: set[str] = {
    "amenity",
    "shop",
    "tourism",
    "historic",
    "leisure",
    "place",
    "healthcare",
    "healthcare:speciality",
    "hospital",
    "clinic",
    "doctors",
    "pharmacy",
    "police",
    "school",
    "college",
    "university",
    "library",
    "community_centre",
    "townhall",
    "courthouse",
    "embassy",
    "consulate",
    "diplomatic",
    "marketplace",
    "supermarket",
    "convenience",
    "mall",
    "restaurant",
    "fast_food",
    "cafe",
    "bar",
    "food_court",
    "toilets",
    "drinking_water",
    #"bench", who tf needs a bench
    #"atm", i am poor
    #"bank", same goes
    #"fuel", don't drive
    #"charging_station", don't drive
    "parking",
    "park",
    "garden",
    "playground",
    "viewpoint",
    "museum",
    "attraction",
    "hotel",
    "hostel",
    "guest_house",
    "camp_site",
    "monument",
    "memorial",
    "archaeological_site",
    "place_of_worship",
    "temple",
    "religion",
    "sport",
    "office",
    "government",
    "industrial",
    "commercial",
    "residential",
}

LABELS_IDS: set[str] = {
    "name",
    "name:en",
    "alt_name",
    "alt_name:en",
    "short_name",
    "short_name:en",
    "official_name",
    "official_name:en",
    "loc_name",
    "loc_name:en",
    "old_name",
    "old_name:en",
    "bridge:name",
    "bridge:name:en",
    "tunnel:name",
    "tunnel:name:en",
    "highway:name",
    "highway:name:en",
    "junction:name",
    "junction:name:en",
    "interchange:name",
    "interchange:name:en",
    "pier:name",
    "pier:name:en",
    "ref",
    "ref:en",
    "ref:HK",
    "ref:hk",
    "local_ref",
    "official_ref",
    "ele",
    "ele:HK",
    "ele:HK:HKPD",
    "ele:WGS84",
    "ele:wgs84",
    "ele:EGM96",
    "MGRS",
}

FALLOUT_FLAVOR: set[str] = {
    "construction", #theres a few of them 
    "military",  # Tactical restricted zones and barracks
    "military_service",  # Identifies branch of military installation
    "abandoned:military",  # Derelict forts and wartime sites
    "ruins:military",  # Historic batteries and crumbling fortifications
    "bunker",  # Subterranean shelter/pillbox markers
    "bunker_type",  # Pillbox / observation post / command bunker icons
    "ruins:bunker_type",  # Destroyed WWII-era bunker classifications
    "abandoned",  # General wasteland / derelict point marker
    "abandoned:building",  # Lootable derelict structures
    "abandoned:place",  # Ghost villages and deserted settlements
    "abandoned:railway",  # Defunct rail lines / exploration corridors
    "abandoned:highway",  # Overgrown or blocked roads
    "abandoned:tunnel",  # Sealed underground passages
    "abandoned:bridge",  # Collapsed or impassable crossings
    "abandoned:man_made",  # Abandoned industrial infrastructure
    "ruins",  # Ruined landmarks on the radar
    "ruins:building",  # Crumbling structures
    "ruins:man_made",  # Shattered engineering works
    "ruined",  # Damaged/ruined status flag
    "disused",  # Offline or mothballed facilities
    "disused:railway",  # Dormant rail infrastructure
    "disused:military",  # Decommissioned defense zones
    "demolished",  # Razed/wiped locations
    "destroyed:highway",  # Impassable severed road segments
    "emergency",  # First-aid, fire, and emergency beacons
    "emergency_access",  # Tactical access routes
    "emergency_service",  # Emergency response hubs
    "emergency_ward_entrance",  # Triage / medbay access
    "emergency_control_centre:fire",  # Command post marker
    "fire_hydrant:type",  # Water/suppression infrastructure
    "fire_station:type",  # Emergency response station
    "ambulance_station",  # Medevac / stimpak supply hubs
    "shelter",  # Fallout / storm / rain shelters
    "shelter_type",  # Distinguishes pavilions, bunkers, transit shelters
    "defensive_works",  # Fortifications and pillbox networks
    "border_zone",  # Closed Area / restricted perimeter zones
    "security_area",  # High-security tactical zones
    "checkpoint",  # Guarded gate / faction checkpoint
    "checkpoint:type",  # Checkpoint classification
    "border_control",  # Frontier / crossing control points
    "prison",  # Detention / raider stronghold aesthetic
    "surveillance",  # Camera / sensor coverage areas
    "surveillance:type",  # Surveillance hardware type

    #not a lot of these
    "barbed_wire",  # Perimeter defense line
    "barbed_tape",  # Razor-wire hazard fencing

    "power",  # Substations, generators, pylons
    "voltage",  # High-voltage grid labeling
    "substation",  # Grid node / power relay points
    "generator:source",  # Fuel, solar, wind, hydro power info
    "generator:type",  # Power generation hardware
    "generator:output:electricity",  # Megawatt/output readout flavor
    "plant:output:electricity",  # Major power plant capacity
    "plant:source",  # Power plant fuel type
    "pylon",  # High-tension tower markers
    "pipeline",  # Fuel/water utility conduits
    "storage_tank",  # Fuel / water depot cylinders
    "pumping_station",  # Water/sewage pumping facilities
    "wastewater_plant",  # Industrial treatment facility
    "water_works",  # Potable water infrastructure
    "landfill",  # Salvage / scrap / waste zones
    "telecom",  # Comms towers and exchanges
    "communication",  # Radio/relay installations
    "communication:radio",  # Broadcast / ham radio towers
    "communication:microwave",  # Point-to-point relay dishes
    "communication:mobile_phone",  # Cell towers
    "communication:amateur_radio:repeater",  # Wasteland radio repeaters
    "communication:aviation",  # Air-traffic comms
    "tower",  # Lookout, radio, and utility towers
    "tower:type",  # Distinguishes comms, observation, water towers
    "radar",  # Radar dome / tracking stations
    "antenna",  # Signal masts
    "mast",  # Vertical radio/comms poles
    "aeroway",  # Airfields, runways, helipads
    "aerodrome",  # Major airbase / airport markers
    "runway",  # Strip geometry
    "heliport",  # Vertibird / extraction pad markers
    "hangar",  # Aircraft shelter structures

    #NO!
    #"cemetery",  # Graveyards and burial grounds
    #"grave_yard",  # Historic/small burial sites
    #"columbarium",  # Niche walls / memorial vaults (common in HK)
    #"crematorium",  # Cremation facilities
    #"mortuary",  # Morgue / medical examiner sites
    #"tomb",  # Notable tomb markers
    #HAVE SOME RESPECT FOR THE PEOPLE
    "hazard",  # General hazard warning marker
    "hazmat",  # Hazardous material restriction/site
    "hazmat:HK:1",  # HK Dangerous Goods Category 1 (Explosives)
    "hazmat:HK:2",  # HK Dangerous Goods Category 2 (Compressed Gases)
    "hazmat:HK:3",  # HK Dangerous Goods Category 3 (Corrosive/Flammable)
    "hazmat:HK:3A",  # HK Dangerous Goods Category 3A (Flammable Liquids)
    "hazmat:HK:5",  # HK Dangerous Goods Category 5 (Inflammable Liquids)
    "hazmat:UN:1202",  # UN 1202 Diesel / Heating oil hazard tag
    "monitoring:radiation",  # Peak Pip-Boy Geiger-counter flavor
    "monitoring:air_quality",  # Environmental sensor stations
    "monitoring:weather",  # Weather telemetry stations
    "monitoring:water_level",  # Flood/surge sensors
    "monitoring:tide_gauge",  # Coastal tide telemetry
    "flood_prone",  # Hazard zone overlay
    "flood_depth",  # Submersion risk readout
    "flood_mark",  # High-water mark indicator
    "defibrillator:location",  # Emergency AED / medical pickup marker
    "seamark:wreck:category",  # Shipwreck markers in HK waters
    "wreck:date_sunk",  # Historical wreck date flavor
    "seamark:lighthouse:category" if False else "seamark:radar_station:category",  # Maritime radar station
    "seamark:radio_station:category",  # Maritime radio beacon
    "seamark:restricted_area:category",  # Restricted naval/coastal zones
    "seamark:cable_submarine:category",  # Underwater comms/power cables
    "seamark:pipeline_submarine:category",  # Underwater fuel/water pipelines
    "submarine",  # Submerged infrastructure flag
    "fuel:JetA1",  # Aviation fuel depot tag
    "fuel:diesel",  # Diesel fuel source
    "fuel:lpg",  # LPG depot tag
    "fuel:cng",  # Compressed natural gas
    "fuel:LH2",  # Liquid hydrogen fuel
    "depot",  # Vehicle/supply depots
    "warehouse",  # Storage / salvage warehouses

    #valid targets
    "data_centre",  # Server/mainframe bunker facilities
    "laboratory",  # Research / science lab POIs
    "telescope",  # Observatory / dome installations
    "survey_point",  # Geodetic triangulation beacons (HK hills)
    "triangulation_point",  # Trig stations for ridge navigation
}

KEEP_KEYS: set[str] = set().union(
    CORE_GEOMETRY,
    TRANSIT_FAST_TRAVEL,
    POIS_LOCALES,
    LABELS_IDS,
    FALLOUT_FLAVOR,
)