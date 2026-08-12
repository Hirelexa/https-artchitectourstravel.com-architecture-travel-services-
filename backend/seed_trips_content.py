import sys
import os
import json
import traceback

# Add backend and we_travel_service to python path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "we_travel_service")))

from app.db_config import SessionLocal
from app import models

db = SessionLocal()

try:
    print("=== SEEDING TRIPS CMS CONTENT (ENG, ESP, FRA) ===")

    # Define all page structure, default English content, and Spanish/French translations
    PAGES_DATA = {
        "home": {
            "title": "Home Page",
            "sections": {
                "hero": {
                    "title": "EXPLORE THE CLASSICS AND THE NEWEST IN ARCHITECTURE FROM ALL OVER THE WORLD.",
                    "subtitle": None,
                    "body": None,
                    "image_url": "https://pub-bb2e103a32db4e198524a2e9ed8f35b4.r2.dev/6d4823fe-69d5-4579-8499-48d13e4219de/id-preview-cb318c79--252dc9de-1cf8-478a-8a5f-d71fba941271.lovable.app-1783427817900.png",
                    "translations": {
                        "ESP": {"title": "EXPLORE LOS CLÁSICOS Y LO MÁS NUEVO DE LA ARQUITECTURA DE TODO EL MUNDO."},
                        "FRA": {"title": "EXPLOREZ LES CLASSIQUES ET LES NOUVEAUTÉS DE L'ARCHITECTURE DU MONDE ENTIER."}
                    }
                },
                "map_marquee_top": {
                    "title": "DARE TO LIVE A DIFFERENT EXPERIENCE · YOU SEE THE WORLD DIFFERENTLY · ARCHITECTURE IS TO BE EXPERIENCED · EXPLORE THE WORLD'S ARCHITECTURE",
                    "subtitle": None,
                    "body": None,
                    "translations": {
                        "ESP": {"title": "ATRÉVETE A VIVIR UNA EXPERIENCIA DIFERENTE · VES EL MUNDO DE OTRA MANERA · LA ARQUITECTURA SE VIVE · EXPLORA LA ARQUITECTURA MUNDIAL"},
                        "FRA": {"title": "OSEZ VIVRE UNE EXPÉRIENCE DIFFÉRENTE · VOYEZ LE MONDE AUTREMENT · L'ARCHITECTURE SE VIT · EXPLOREZ L'ARCHITECTURE DU MONDE"}
                    }
                },
                "map_marquee_bottom": {
                    "title": "TRIPS DESIGNED BY ARCHITECTS FOR ARCHITECTS · THE WORLD IS NOT JUST TO BE VISITED; IT IS TO BE UNDERSTOOD, LIVED, AND ENVISIONED ·",
                    "subtitle": None,
                    "body": None,
                    "translations": {
                        "ESP": {"title": "VIAJES DISEÑADOS POR ARQUITECTOS PARA ARQUITECTOS · EL MUNDO NO ES SÓLO PARA SER VISITADO; ES PARA SER COMPRENDIDO, VIVIDO Y VISUALIZADO ·"},
                        "FRA": {"title": "VOYAGES CONÇUS PAR DES ARCHITECTES POUR DES ARCHITECTES · LE MONDE N'EST PAS SEULEMENT À VISITER; IL EST À COMPRENDRE, À VIVRE ET À ENVISAGER ·"}
                    }
                },
                "scheduled_packages": {
                    "title": "Scheduled Travel",
                    "subtitle": "Guaranteed departures",
                    "body": "JOIN A SCHEDULED TRIP · RESERVE YOUR SLOT TODAY ·",
                    "translations": {
                        "ESP": {
                            "title": "Viajes Programados",
                            "subtitle": "Salidas garantizadas",
                            "body": "ÚNETE A UN VIAJE PROGRAMADO · RESERVA TU PLAZA HOY ·"
                        },
                        "FRA": {
                            "title": "Voyages Programmés",
                            "subtitle": "Départs garantis",
                            "body": "REJOIGNEZ UN VOYAGE PROGRAMMÉ · RÉSERVEZ VOTRE PLACE AUJOURD'HUI ·"
                        }
                    }
                },
                "proposed_trips": {
                    "title": "Proposed Trips",
                    "subtitle": "Register your interest",
                    "body": "We design new itineraries year-round. When enough travelers register interest in a proposed trip, we set the dates and open bookings. Registering is free and non-binding.",
                    "translations": {
                        "ESP": {
                            "title": "Viajes Propuestos",
                            "subtitle": "Registre su interés",
                            "body": "Diseñamos nuevos itinerarios durante todo el año. Cuando suficientes viajeros registran interés en un viaje propuesto, fijamos las fechas y abrimos las reservas. Registrarse es gratis y no vinculante."
                        },
                        "FRA": {
                            "title": "Voyages Proposés",
                            "subtitle": "Inscrivez votre intérêt",
                            "body": "Nous concevons de nouveaux itinéraires tout au long de l'année. Lorsque suffisamment de voyageurs manifestent leur intérêt pour un voyage proposé, nous fixons les dates et ouvrons les réservations. L'inscription est gratuite et sans engagement."
                        }
                    },
                    "items": [
                        {
                            "title": "Marrakech — Contemporary & Vernacular",
                            "link_url": "/trips/marrakech",
                            "translations": {
                                "ESP": {"title": "Marrakech — Contemporáneo y Vernáculo"},
                                "FRA": {"title": "Marrakech — Contemporain et Vernaculaire"}
                            }
                        },
                        {
                            "title": "Chicago — Birth of the Skyscraper",
                            "link_url": "/trips/chicago",
                            "translations": {
                                "ESP": {"title": "Chicago — El Nacimiento del Rascacielos"},
                                "FRA": {"title": "Chicago — Naissance du Gratte-ciel"}
                            }
                        },
                        {
                            "title": "Copenhagen — Sustainable Urbanism",
                            "link_url": "/trips/copenhagen",
                            "translations": {
                                "ESP": {"title": "Copenhague — Urbanismo Sostenible"},
                                "FRA": {"title": "Copenhague — Urbanisme Durable"}
                            }
                        },
                        {
                            "title": "Porto — Álvaro Siza Legacy",
                            "link_url": "/trips/porto",
                            "translations": {
                                "ESP": {"title": "Oporto — El Legado de Álvaro Siza"},
                                "FRA": {"title": "Porto — L'Héritage d'Álvaro Siza"}
                            }
                        }
                    ]
                }
            }
        },
        "services": {
            "title": "Services Page",
            "sections": {
                "hero": {
                    "subtitle": "Travel services",
                    "title": "Built for\nArchitects",
                    "body": "We handle the complete travel organization so you can focus on the architectural study and experience.",
                    "image_url": "https://pub-bb2e103a32db4e198524a2e9ed8f35b4.r2.dev/6d4823fe-69d5-4579-8499-48d13e4219de/id-preview-cb318c79--252dc9de-1cf8-478a-8a5f-d71fba941271.lovable.app-1783427817900.png",
                    "translations": {
                        "ESP": {
                            "subtitle": "Servicios de viaje",
                            "title": "Creado para\nArquitectos",
                            "body": "Nos encargamos de toda la organización del viaje para que puedas concentrarte en el estudio y la experiencia arquitectónica."
                        },
                        "FRA": {
                            "subtitle": "Services de voyage",
                            "title": "Conçu pour les\nArchitectes",
                            "body": "Nous nous occupons de toute l'organisation du voyage afin que vous puissiez vous concentrer sur l'étude et l'expérience architecturale."
                        }
                    }
                },
                "group-trips": {
                    "title": "Group Trips",
                    "body": "Tailor-made itineraries for universities, colleges, and student groups.",
                    "translations": {
                        "ESP": {
                            "title": "Viajes de Grupo",
                            "body": "Itinerarios a medida para universidades, colegios y grupos de estudiantes."
                        },
                        "FRA": {
                            "title": "Voyages de Groupe",
                            "body": "Itineraires sur mesure pour les universités, les écoles et les groupes d'étudiants."
                        }
                    },
                    "items": [
                        {
                            "title": "Agreements with universities for travel programs valid as academic credits",
                            "translations": {
                                "ESP": {"title": "Convenios con universidades para programas de viajes válidos como créditos académicos"},
                                "FRA": {"title": "Accords avec les universités pour des programmes de voyage valables comme crédits académiques"}
                            }
                        },
                        {
                            "title": "Planned side by side with the group's own teacher for a perfect itinerary",
                            "translations": {
                                "ESP": {"title": "Planificado codo con codo con el propio profesor del grupo para un itinerario perfecto"},
                                "FRA": {"title": "Planifié côte à côte avec le propre enseignant du groupe pour un itinéraire parfait"}
                            }
                        },
                        {
                            "title": "Youth hostels or pensions used where possible, and coach travel over flights on long routes, to keep costs down",
                            "translations": {
                                "ESP": {"title": "Se utilizan albergues juveniles o pensiones siempre que es posible, y se prefiere el autobús al avión en trayectos largos, para abaratar costes"},
                                "FRA": {"title": "Auberges de jeunesse ou pensions utilisées dans la mesure du possible, et voyage en autocar plutôt qu'en avion sur les longs trajets, pour réduire les coûts"}
                            }
                        },
                        {
                            "title": "Free to follow our proposed route or set your own, under our advice",
                            "translations": {
                                "ESP": {"title": "Libertad para seguir nuestra ruta propuesta o definir la tuya propia, bajo nuestro asesoramiento"},
                                "FRA": {"title": "Libre de suivre notre itinéraire proposé ou de définir le vôtre, sous nos conseils"}
                            }
                        }
                    ]
                },
                "custom-itineraries": {
                    "title": "Custom Itineraries",
                    "body": "Private trips tailored to your interests and schedule.",
                    "translations": {
                        "ESP": {
                            "title": "Itinerarios Personalizados",
                            "body": "Viajes privados adaptados a tus intereses y horarios."
                        },
                        "FRA": {
                            "title": "Itinéraires Personnalisés",
                            "body": "Voyages privés adaptés à vos intérêts et à votre emploi du temps."
                        }
                    },
                    "items": [
                        {
                            "title": "Themes include oenology, painting, sculpture, urban art, graffiti, blues and jazz, and classical music",
                            "translations": {
                                "ESP": {"title": "Los temas incluyen enología, pintura, escultura, arte urbano, graffiti, blues y jazz, y música clásica"},
                                "FRA": {"title": "Les thèmes comprennent l'œnologie, la peinture, la sculpture, l'art urbain, le graffiti, le blues et le jazz, et la musique classique"}
                            }
                        },
                        {
                            "title": "Meetings with renowned professionals, artists and specialists – visiting their wineries, workshops and offices",
                            "translations": {
                                "ESP": {"title": "Encuentros con reconocidos profesionales, artistas y especialistas – visitando sus bodegas, talleres y despachos"},
                                "FRA": {"title": "Rencontres avec des professionnels, artistes et spécialistes de renom – visite de leurs caves, ateliers et bureaux"}
                            }
                        },
                        {
                            "title": "Join a scheduled departure or arrange your own route to suit you",
                            "translations": {
                                "ESP": {"title": "Únete a una salida programada o organiza tu propia ruta a tu medida"},
                                "FRA": {"title": "Rejoignez un départ programmé ou organisez votre propre itinéraire selon vos besoins"}
                            }
                        },
                        {
                            "title": "Local experts reserve tickets to museums and current events and handle the full itinerary",
                            "translations": {
                                "ESP": {"title": "Expertos locales reservan entradas para museos y eventos de actualidad y gestionan todo el itinerario"},
                                "FRA": {"title": "Des experts locaux réservent les billets pour les musées et les événements actuels et gèrent l'ensemble de l'itinéraire"}
                            }
                        }
                    ]
                },
                "corporate": {
                    "title": "Corporate Journeys",
                    "body": "Seminars, events, and business trips designed for architects' firms and associations.",
                    "translations": {
                        "ESP": {
                            "title": "Viajes Corporativos",
                            "body": "Seminarios, eventos y viajes de negocios diseñados para estudios y asociaciones de arquitectos."
                        },
                        "FRA": {
                            "title": "Voyages d'Affaires",
                            "body": "Séminaires, événements et voyages d'affaires conçus pour les cabinets et associations d'architectes."
                        }
                    },
                    "items": [
                        {
                            "title": "Tailor-made itineraries for architects' associations and private companies",
                            "translations": {
                                "ESP": {"title": "Itinerarios a medida para colegios de arquitectos y empresas privadas"},
                                "FRA": {"title": "Itinéraires sur mesure pour les associations d'architectes et les entreprises privées"}
                            }
                        },
                        {
                            "title": "Seminars and workshops that update professionals' work systems, with meetings between experts",
                            "translations": {
                                "ESP": {"title": "Seminarios y talleres que actualizan los sistemas de trabajo de los profesionales, con encuentros entre expertos"},
                                "FRA": {"title": "Séminaires et ateliers qui actualisent les systèmes de travail des professionnels, avec des réunions entre experts"}
                            }
                        },
                        {
                            "title": "Strengthens client relationships – a shared trip is part of a company's marketing strategy",
                            "translations": {
                                "ESP": {"title": "Fortalece las relaciones con los clientes – un viaje compartido forma parte de la estrategia de marketing de una empresa"},
                                "FRA": {"title": "Renforce les relations avec les clients – un voyage partagé fait partie de la stratégie marketing d'une entreprise"}
                            }
                        },
                        {
                            "title": "Built for groups from different fields starting to work together on a shared project",
                            "translations": {
                                "ESP": {"title": "Creado para grupos de diferentes ámbitos que empiezan a trabajar juntos en un proyecto compartido"},
                                "FRA": {"title": "Conçu pour des groupes de différents horizons commençant à travailler ensemble sur un projet partagé"}
                            }
                        }
                    ]
                },
                "what_we_handle": {
                    "subtitle": "Full logistics",
                    "title": "What we handle",
                    "translations": {
                        "ESP": {
                            "subtitle": "Logística completa",
                            "title": "Lo que gestionamos"
                        },
                        "FRA": {
                            "subtitle": "Logistique complète",
                            "title": "Ce que nous gérons"
                        }
                    },
                    "items": [
                        {
                            "title": "Itinerary advice tailored to the purpose of your trip or guided tour",
                            "translations": {
                                "ESP": {"title": "Asesoramiento de itinerarios adaptados a la finalidad de su viaje o visita guiada"},
                                "FRA": {"title": "Conseils d'itinéraire adaptés au but de votre voyage ou visite guidée"}
                            }
                        },
                        {
                            "title": "Room reservations and organization of presentations and seminars",
                            "translations": {
                                "ESP": {"title": "Reservas de salas y organización de presentaciones y seminarios"},
                                "FRA": {"title": "Réservations de salles et organisation de présentations et de séminaires"}
                            }
                        },
                        {
                            "title": "Contacts at destination with renowned architects and designers",
                            "translations": {
                                "ESP": {"title": "Contactos en destino con reconocidos arquitectos y diseñadores"},
                                "FRA": {"title": "Contacts à destination avec des architectes et designers renommés"}
                            }
                        },
                        {
                            "title": "Research and documentation of the sites and cities to visit",
                            "translations": {
                                "ESP": {"title": "Investigación y documentación de los lugares y ciudades a visitar"},
                                "FRA": {"title": "Recherche et documentation des sites et des villes à visiter"}
                            }
                        },
                        {
                            "title": "Full logistics management – transportation, accommodation, support, visas and more",
                            "translations": {
                                "ESP": {"title": "Gestión logística integral – transporte, alojamiento, asistencia, visados y más"},
                                "FRA": {"title": "Gestion logistique complète – transport, hébergement, assistance, visas et plus"}
                            }
                        },
                        {
                            "title": "Ticket purchasing for museums and exhibitions",
                            "translations": {
                                "ESP": {"title": "Compra de entradas para museos y exposiciones"},
                                "FRA": {"title": "Achat de billets pour les musées et les expositions"}
                            }
                        }
                    ]
                }
            }
        },
        "about": {
            "title": "About Page",
            "sections": {
                "hero": {
                    "subtitle": "About us / Since 2005",
                    "title": "Curated by\nArchitects",
                    "body": "Trips, experiences, and places. All in one service.",
                    "image_url": "https://pub-bb2e103a32db4e198524a2e9ed8f35b4.r2.dev/6d4823fe-69d5-4579-8499-48d13e4219de/id-preview-cb318c79--252dc9de-1cf8-478a-8a5f-d71fba941271.lovable.app-1783427817900.png",
                    "translations": {
                        "ESP": {
                            "subtitle": "Sobre nosotros / Desde 2005",
                            "title": "Comisariado por\nArquitectos",
                            "body": "Viajes, experiencias y lugares. Todo en un solo servicio."
                        },
                        "FRA": {
                            "subtitle": "À propos de nous / Depuis 2005",
                            "title": "Géré par des\nArchitectes",
                            "body": "Voyages, expériences et lieux. Tout en un seul service."
                        }
                    }
                },
                "mission": {
                    "title": "Your travel & event partner around the world",
                    "body": "Artchitectours is the world's reference travel, tours and events agency related to architecture and urban planning worldwide. We began in 2005 doing guided visits with architects in Barcelona, and since then our vocation has been to expand ourselves, covering new countries and cities all over the world.\n\nOur team, formed by local collaborator architects around the world, works to spread architecture, urbanism and design through their passion and knowledge. Our headquarters are in Barcelona, where our architects' team designs and prepares your tailor-made journey or event.\n\nWe work with architecture firms, colleges and universities, and tourism and event agencies worldwide — building thematic trips around architecture, art and design.\n\nEvery itinerary is designed and vetted by a practicing architect, not a generic tour operator — from the first site visit to the final published program, the goal is always the same: get closer to the buildings, the people who made them, and the cities that grew around them.\n\nToday that means a standing network of local collaborators on the ground across Europe, the Americas and beyond, so every trip we run — however far from Barcelona — still opens the doors a purely commercial tour never could.",
                    "translations": {
                        "ESP": {
                            "title": "Su socio de viajes y eventos en todo el mundo",
                            "body": "Artchitectours es la agencia de viajes, circuitos y eventos de referencia mundial relacionada con la arquitectura y el urbanismo en todo el mundo. Empezamos en 2005 realizando visitas guiadas con arquitectos en Barcelona, y desde entonces nuestra vocación ha sido expandirnos, cubriendo nuevos países y ciudades de todo el mundo.\n\nNuestro equipo, formado por arquitectos colaboradores locales de todo el mundo, trabaja para difundir la arquitectura, el urbanismo y el diseño a través de su pasión y conocimientos. Nuestra sede central está en Barcelona, donde nuestro equipo de arquitectos diseña y prepara su viaje o evento a medida.\n\nTrabajamos con despachos de arquitectura, colegios y universidades, y agencias de turismo y eventos de todo el mundo, construyendo viajes temáticos en torno al arquitectura, el arte y el diseño.\n\nCada itinerario es diseñado y examinado por un arquitecto en ejercicio, no por un operador turístico genérico; desde la primera visita al lugar hasta el programa publicado definitivo, el objetivo es siempre el mismo: acercarse a los edificios, a las personas que los construyeron y a las ciudades que crecieron a su alrededor.\n\nHoy en día, eso se traduce en una red estable de colaboradores locales sobre el terreno en toda Europa, América y más allá, de modo que cada viaje que realizamos, por lejos que esté de Barcelona, abre las puertas que un circuito puramente comercial nunca podría abrir."
                        },
                        "FRA": {
                            "title": "Votre partenaire voyages et événements à travers le monde",
                            "body": "Artchitectours est l'agence de voyages, de circuits et d'événements de référence mondiale liée à l'architecture et à l'urbanisme dans le monde entier. Nous avons commencé en 2005 par des visites guidées avec des architectes à Barcelone, et depuis, notre vocation est de nous développer, en couvrant de nouveaux pays et de nouvelles villes dans le monde entier.\n\nNotre équipe, formée d'architectes collaborateurs locaux du monde entier, s'efforce de diffuser l'architecture, l'urbanisme et le design grâce à sa passion et à ses connaissances. Notre siège social est à Barcelone, où notre équipe d'architectes conçoit et prépare votre voyage ou événement sur mesure.\n\nWe work with architecture firms, colleges and universities, and tourism and event agencies worldwide — building thematic trips around architecture, art and design.\n\nEvery itinerary is designed and vetted by a practicing architect, not a generic tour operator — from the first site visit to the final published program, the goal is always the same: get closer to the buildings, the people who made them, and the cities that grew around them.\n\nToday that means a standing network of local collaborators on the ground across Europe, the Americas and beyond, so every trip we run — however far from Barcelona — still opens the doors a purely commercial tour never could."
                        }
                    }
                },
                "logo_marquee": {
                    "subtitle": "Trusted by architecture schools, firms and institutions worldwide",
                    "title": "COAC · Catalonia · CTAV · Valencia · ETSAB Barcelona · UPC · UIC Barcelona · Mackenzie University · American Institute of Architects · Mies van der Rohe Foundation · Boscolo Travel Inside · American Express",
                    "translations": {
                        "ESP": {
                            "subtitle": "Con la confianza de escuelas, firmas e instituciones de arquitectura de todo el mundo",
                            "title": "COAC · Cataluña · CTAV · Valencia · ETSAB Barcelona · UPC · UIC Barcelona · Universidad Mackenzie · Instituto Americano de Arquitectos · Fundación Mies van der Rohe · Boscolo Travel Inside · American Express"
                        },
                        "FRA": {
                            "subtitle": "Reconnu par les écoles d'architecture, les cabinets et les institutions du monde entier",
                            "title": "COAC · Catalogne · CTAV · Valence · ETSAB Barcelone · UPC · UIC Barcelone · Université Mackenzie · American Institute of Architects · Fondation Mies van der Rohe · Boscolo Travel Inside · American Express"
                        }
                    }
                },
                "network": {
                    "title": "Local architects, everywhere you land",
                    "translations": {
                        "ESP": {"title": "Arquitectos locales, dondequiera que aterrices"},
                        "FRA": {"title": "Des architectes locaux, partout où vous atterrissez"}
                    },
                    "items": [
                        {
                            "title": "Brazil",
                            "translations": {
                                "ESP": {"title": "Brasil"},
                                "FRA": {"title": "Brésil"}
                            }
                        },
                        {
                            "title": "Morocco",
                            "translations": {
                                "ESP": {"title": "Marruecos"},
                                "FRA": {"title": "Maroc"}
                            }
                        },
                        {
                            "title": "Japan",
                            "translations": {
                                "ESP": {"title": "Japón"},
                                "FRA": {"title": "Japon"}
                            }
                        },
                        {
                            "title": "Portugal",
                            "translations": {
                                "ESP": {"title": "Portugal"},
                                "FRA": {"title": "Portugal"}
                            }
                        }
                    ]
                },
                "network_links": {
                    "subtitle": "We also run dedicated local-language sites – each link below opens a separate Artchitectours website",
                    "translations": {
                        "ESP": {"subtitle": "También gestionamos sitios dedicados en el idioma local: cada enlace a continuación abre un sitio web de Artchitectours independiente."},
                        "FRA": {"subtitle": "Nous gérons également des sites dédiés dans la langue locale – chaque lien ci-dessous ouvre un site web Artchitectours distinct."}
                    },
                    "items": [
                        {
                            "title": "English",
                            "link_url": "https://www.artchitectours.com/",
                            "translations": {
                                "ESP": {"title": "Inglés"},
                                "FRA": {"title": "Anglais"}
                            }
                        },
                        {
                            "title": "Spain",
                            "link_url": "https://artchitectours.es",
                            "translations": {
                                "ESP": {"title": "España"},
                                "FRA": {"title": "Espagne"}
                            }
                        },
                        {
                            "title": "France",
                            "link_url": "https://artchitectours.fr",
                            "translations": {
                                "ESP": {"title": "Francia"},
                                "FRA": {"title": "France"}
                            }
                        },
                        {
                            "title": "Catalonia",
                            "link_url": "https://artchitectours.cat",
                            "translations": {
                                "ESP": {"title": "Cataluña"},
                                "FRA": {"title": "Catalogne"}
                            }
                        },
                        {
                            "title": "Brazil",
                            "link_url": "https://artchitectours.com.br",
                            "translations": {
                                "ESP": {"title": "Brasil"},
                                "FRA": {"title": "Brésil"}
                            }
                        }
                    ]
                },
                "csr_intro": {
                    "title": "Corporate Social Responsibility",
                    "subtitle": "Our commitment",
                    "body": "We prioritize sustainable, ethical travel practices.",
                    "translations": {
                        "ESP": {
                            "title": "Responsabilidad Social Corporativa",
                            "subtitle": "Nuestro compromiso",
                            "body": "Priorizamos las prácticas de viaje sostenibles y éticas."
                        },
                        "FRA": {
                            "title": "Responsabilité Sociale des Entreprises",
                            "subtitle": "Notre engagement",
                            "body": "Nous privilégions les pratiques de voyage durables et éthiques."
                        }
                    }
                },
                "csr_unicef": {
                    "title": "UNICEF · Pymes Amigas",
                    "subtitle": "Partner since 2021",
                    "translations": {
                        "ESP": {
                            "title": "UNICEF · Pymes Amigas",
                            "subtitle": "Socio desde 2021"
                        },
                        "FRA": {
                            "title": "UNICEF · Pymes Amigas",
                            "subtitle": "Partenaire depuis 2021"
                        }
                    }
                },
                "csr_unicef_stats": {
                    "translations": {},
                    "items": [
                        {
                            "title": "28.5M",
                            "body": "Children reached",
                            "translations": {
                                "ESP": {"title": "28,5 millones", "body": "Niños alcanzados"},
                                "FRA": {"title": "28,5 millions", "body": "Enfants touchés"}
                            }
                        },
                        {
                            "title": "13",
                            "body": "Emergency responses supported",
                            "translations": {
                                "ESP": {"title": "13", "body": "Respuestas de emergencia apoyadas"},
                                "FRA": {"title": "13", "body": "Réponses d'urgence soutenues"}
                            }
                        }
                    ]
                },
                "csr_co2": {
                    "title": "CO₂ Footprint",
                    "subtitle": "Carbon offsetting",
                    "body": "We offset our carbon footprint through certified global reforestation projects.",
                    "translations": {
                        "ESP": {
                            "title": "Huella de CO₂",
                            "subtitle": "Compensación de carbono",
                            "body": "Compensamos nuestra huella de carbono a través de proyectos certificados de reforestación global."
                        },
                        "FRA": {
                            "title": "Empreinte CO₂",
                            "subtitle": "Compensation carbone",
                            "body": "Nous compensons notre empreinte carbone par le biais de projets mondiaux de reforestation certifiés."
                        }
                    }
                },
                "csr_co2_table": {
                    "translations": {},
                    "items": [
                        {
                            "title": "Finland · Alvar Aalto",
                            "subtitle": "8",
                            "body": "150 kg CO₂",
                            "translations": {
                                "ESP": {"title": "Finlandia · Alvar Aalto", "subtitle": "8", "body": "150 kg de CO₂"},
                                "FRA": {"title": "Finlande · Alvar Aalto", "subtitle": "8", "body": "150 kg de CO₂"}
                            }
                        },
                        {
                            "title": "Barcelona · Legacy Architecture",
                            "subtitle": "7",
                            "body": "120 kg CO₂",
                            "translations": {
                                "ESP": {"title": "Barcelona · Arquitectura heredada", "subtitle": "7", "body": "120 kg de CO₂"},
                                "FRA": {"title": "Barcelone · Architecture historique", "subtitle": "7", "body": "120 kg de CO₂"}
                            }
                        },
                        {
                            "title": "Japan",
                            "subtitle": "15",
                            "body": "340 kg CO₂",
                            "translations": {
                                "ESP": {"title": "Japón", "subtitle": "15", "body": "340 kg de CO₂"},
                                "FRA": {"title": "Japon", "subtitle": "15", "body": "340 kg de CO₂"}
                            }
                        }
                    ]
                },
                "csr_principles": {
                    "translations": {},
                    "items": [
                        {
                            "title": "Sustainable travel",
                            "body": "We prioritize eco-friendly travel options and support local businesses to minimize our carbon footprint.",
                            "translations": {
                                "ESP": {"title": "Viajes sostenibles", "body": "Priorizamos opciones de viaje ecológicas y apoyamos a las empresas locales para minimizar nuestra huella de carbono."},
                                "FRA": {"title": "Voyages durables", "body": "Nous accordons la priorité aux options de voyage respectueuses de l'environnement et soutenons les entreprises locales afin de minimiser notre empreinte carbone."}
                            }
                        },
                        {
                            "title": "Community connection",
                            "body": "Our tours are designed to respect local cultures and foster genuine engagement with the communities we visit.",
                            "translations": {
                                "ESP": {"title": "Conexión comunitaria", "body": "Nuestros circuitos están diseñados para respetar las culturas locales y fomentar un compromiso genuino con las comunidades que visitamos."},
                                "FRA": {"title": "Lien avec la communauté", "body": "Nos circuits sont conçus pour respecter les cultures locales et favoriser un engagement sincère avec les communautés que nous visitons."}
                            }
                        },
                        {
                            "title": "Education & awareness",
                            "body": "We raise awareness about architectural conservation and sustainable design through our travel programs.",
                            "translations": {
                                "ESP": {"title": "Educación y sensibilización", "body": "Sensibilizamos sobre la conservación del patrimonio arquitectónico y el diseño sostenible a través de nuestros programas de viajes."},
                                "FRA": {"title": "Éducation et sensibilisation", "body": "Nous sensibilisons à la conservation de l'architecture et à la conception durable par le biais de nos programmes de voyage."}
                            }
                        },
                        {
                            "title": "Local partnerships",
                            "body": "A portion of our profits is allocated to local organizations focused on conservation, education and community development.",
                            "translations": {
                                "ESP": {"title": "Asociaciones locales", "body": "Una parte de nuestros beneficios se destina a organizaciones locales centradas en la conservación, la educación y el desarrollo comunitario."},
                                "FRA": {"title": "Partenariats locaux", "body": "Une partie de nos bénéfices est allouée à des organisations locales axées sur la conservation, l'éducation et le développement communautaire."}
                            }
                        },
                        {
                            "title": "Employee development",
                            "body": "We invest in training our own team, so socially responsible practice runs through every trip we design.",
                            "translations": {
                                "ESP": {"title": "Desarrollo de empleados", "body": "Invertimos en la formación de nuestro propio equipo, de modo que las prácticas socialmente responsables forman parte de cada viaje que diseñamos."},
                                "FRA": {"title": "Développement des employés", "body": "Nous investissons dans la formation de notre propre équipe, afin que des pratiques socialement responsables accompagnent chaque voyage que nous concevons."}
                            }
                        }
                    ]
                }
            }
        },
        "contact": {
            "title": "Contact Page",
            "sections": {
                "hero": {
                    "title": "Say hello.\nStart planning.",
                    "subtitle": None,
                    "body": None,
                    "image_url": "https://pub-bb2e103a32db4e198524a2e9ed8f35b4.r2.dev/6d4823fe-69d5-4579-8499-48d13e4219de/id-preview-cb318c79--252dc9de-1cf8-478a-8a5f-d71fba941271.lovable.app-1783427817900.png",
                    "translations": {
                        "ESP": {"title": "Diga hola.\nEmpiece a planificar."},
                        "FRA": {"title": "Dites bonjour.\nCommencez à planifier."}
                    }
                },
                "info": {
                    "title": "Tell us about your trip",
                    "body": "Do you want to receive information about one of our services or destinations? Contact us!",
                    "subtitle": "Email · info@artchitectours.com\nSkype · Artchitectourstravel\nSpain · +34 935 196 690\nU.S. · +1 646 741 2375\nU.K. · +44 203 318 2153\nFrance · +33 184 886 993\nMexico · +52 554 161 4970\nBrazil · +55 113 958 8474\nHeadquarters · Barcelona · ES\nMon–Fri · 9:30am–6pm CET\nResponse within 24/48 hours, Mon–Fri.",
                    "translations": {
                        "ESP": {
                            "title": "Cuéntenos sobre su viaje",
                            "body": "¿Desea recibir información sobre alguno de nuestros servicios o destinos? ¡Contáctenos!",
                            "subtitle": "Email · info@artchitectours.com\nSkype · Artchitectourstravel\nEspaña · +34 935 196 690\nEE. UU. · +1 646 741 2375\nReino Unido · +44 203 318 2153\nFrancia · +33 184 886 993\nMéxico · +52 554 161 4970\nBrasil · +55 113 958 8474\nSede · Barcelona · ES\nLun–Vie · 9:30am–6pm CET\nRespuesta en 24/48 horas, Lun-Vie."
                        },
                        "FRA": {
                            "title": "Parlez-nous de votre voyage",
                            "body": "Vous souhaitez recevoir des informations sur l'un de nos services ou l'une de nos destinations ? Contactez-nous !",
                            "subtitle": "Email · info@artchitectours.com\nSkype · Artchitectourstravel\nEspagne · +34 935 196 690\nÉtats-Unis · +1 646 741 2375\nRoyaume-Uni · +44 203 318 2153\nFrance · +33 184 886 993\nMexique · +52 554 161 4970\nBrésil · +55 113 958 8474\nSiège social · Barcelone · ES\nLun–Ven · 9h30–18h00 CET\nRéponse sous 24/48 heures, Lun-Ven."
                        }
                    }
                },
                "social": {
                    "translations": {},
                    "items": [
                        {
                            "title": "Facebook",
                            "link_url": "https://www.facebook.com/artchitectourstravel",
                            "translations": {
                                "ESP": {"title": "Facebook"},
                                "FRA": {"title": "Facebook"}
                            }
                        },
                        {
                            "title": "Google Reviews",
                            "link_url": "https://www.google.com/maps/search/?api=1&query=Artchitectours",
                            "translations": {
                                "ESP": {"title": "Reseñas de Google"},
                                "FRA": {"title": "Avis Google"}
                            }
                        },
                        {
                            "title": "Instagram",
                            "link_url": "https://www.instagram.com/artchitectours/",
                            "translations": {
                                "ESP": {"title": "Instagram"},
                                "FRA": {"title": "Instagram"}
                            }
                        },
                        {
                            "title": "Youtube",
                            "link_url": "https://www.youtube.com/user/artchitectoursEsp",
                            "translations": {
                                "ESP": {"title": "Youtube"},
                                "FRA": {"title": "Youtube"}
                            }
                        },
                        {
                            "title": "Email",
                            "link_url": "mailto:info@artchitectours.com",
                            "translations": {
                                "ESP": {"title": "Correo electrónico"},
                                "FRA": {"title": "E-mail"}
                            }
                        },
                        {
                            "title": "TripAdvisor",
                            "link_url": "https://www.tripadvisor.es/Attraction_Review-g187497-d3916526-Reviews-Artchitectours-Barcelona_Catalonia.html",
                            "translations": {
                                "ESP": {"title": "TripAdvisor"},
                                "FRA": {"title": "TripAdvisor"}
                            }
                        }
                    ]
                },
                "worldwide": {
                    "subtitle": "Also on the ground in Brazil",
                    "title": "Local sites, everywhere we go",
                    "image_url": "https://pub-bb2e103a32db4e198524a2e9ed8f35b4.r2.dev/6d4823fe-69d5-4579-8499-48d13e4219de/id-preview-cb318c79--252dc9de-1cf8-478a-8a5f-d71fba941271.lovable.app-1783427817900.png",
                    "translations": {
                        "ESP": {
                            "subtitle": "También sobre el terreno en Brasil",
                            "title": "Sitios locales, dondequiera que vayamos"
                        },
                        "FRA": {
                            "subtitle": "Également sur le terrain au Brésil",
                            "title": "Sites locaux, partout où nous allons"
                        }
                    },
                    "items": [
                        {
                            "title": "Spain",
                            "link_url": "https://viajesarquitectura.com",
                            "translations": {
                                "ESP": {"title": "España"},
                                "FRA": {"title": "Espagne"}
                            }
                        },
                        {
                            "title": "France",
                            "link_url": "https://voyagesarchitecture.fr",
                            "translations": {
                                "ESP": {"title": "Francia"},
                                "FRA": {"title": "France"}
                            }
                        },
                        {
                            "title": "Catalonia",
                            "link_url": "https://artchitectours.cat",
                            "translations": {
                                "ESP": {"title": "Cataluña"},
                                "FRA": {"title": "Catalogne"}
                            }
                        },
                        {
                            "title": "Brazil",
                            "link_url": "https://artchitectours.com.br",
                            "translations": {
                                "ESP": {"title": "Brasil"},
                                "FRA": {"title": "Brésil"}
                            }
                        }
                    ]
                },
                "passport": {
                    "subtitle": "Loyalty Program",
                    "title": "Artchitectours Passport",
                    "body": "Artchitectours wants to reward your loyalty — thank you for trusting us. Every trip or guided tour booked earns you a visa in your digital passport (delivered as a PDF); collect them to unlock better discounts on what comes next.",
                    "image_url": "https://pub-bb2e103a32db4e198524a2e9ed8f35b4.r2.dev/6d4823fe-69d5-4579-8499-48d13e4219de/id-preview-cb318c79--252dc9de-1cf8-478a-8a5f-d71fba941271.lovable.app-1783427817900.png",
                    "translations": {
                        "ESP": {
                            "subtitle": "Programa de Fidelidad",
                            "title": "Pasaporte Artchitectours",
                            "body": "Artchitectours quiere premiar su fidelidad — gracias por confiar en nosotros. Cada viaje o visita guiada reservada le otorga un visado en su pasaporte digital (entregado en PDF); acumúlelos para desbloquear mejores descuentos en sus próximos viajes."
                        },
                        "FRA": {
                            "subtitle": "Programme de Fidélité",
                            "title": "Passeport Artchitectours",
                            "body": "Artchitectours souhaite récompenser votre fidélité — merci pour votre confiance. Chaque voyage ou visite guidée réservé vous rapporte un visa dans votre passeport numérique (délivré sous forme de PDF) ; collectionnez-les pour bénéficier de meilleures réductions sur vos prochains voyages."
                        }
                    }
                },
                "passport_trips": {
                    "translations": {},
                    "items": [
                        {
                            "title": "From 2 trips",
                            "body": "5% off",
                            "translations": {
                                "ESP": {"title": "Desde 2 viajes", "body": "5% de descuento"},
                                "FRA": {"title": "À partir de 2 voyages", "body": "5% de réduction"}
                            }
                        },
                        {
                            "title": "From 3–4 trips",
                            "body": "10% off",
                            "translations": {
                                "ESP": {"title": "Desde 3-4 viajes", "body": "10% de descuento"},
                                "FRA": {"title": "À partir de 3-4 voyages", "body": "10% de réduction"}
                            }
                        },
                        {
                            "title": "From 5–6 trips",
                            "body": "15% off",
                            "translations": {
                                "ESP": {"title": "Desde 5-6 viajes", "body": "15% de descuento"},
                                "FRA": {"title": "À partir de 5-6 voyages", "body": "15% de réduction"}
                            }
                        },
                        {
                            "title": "From 7–8 trips",
                            "body": "20% off",
                            "translations": {
                                "ESP": {"title": "Desde 7-8 viajes", "body": "20% de descuento"},
                                "FRA": {"title": "À partir de 7-8 voyages", "body": "20% de réduction"}
                            }
                        }
                    ]
                },
                "passport_visits": {
                    "translations": {},
                    "items": [
                        {
                            "title": "From 2 visits",
                            "body": "10% off",
                            "translations": {
                                "ESP": {"title": "Desde 2 visitas", "body": "10% de descuento"},
                                "FRA": {"title": "À partir de 2 visites", "body": "10% de réduction"}
                            }
                        },
                        {
                            "title": "From 3–4 visits",
                            "body": "20% off",
                            "translations": {
                                "ESP": {"title": "Desde 3-4 visitas", "body": "20% de descuento"},
                                "FRA": {"title": "À partir de 3-4 visites", "body": "20% de réduction"}
                            }
                        },
                        {
                            "title": "From 5–6 visits",
                            "body": "25% off",
                            "translations": {
                                "ESP": {"title": "Desde 5-6 visitas", "body": "25% de descuento"},
                                "FRA": {"title": "À partir de 5-6 visites", "body": "25% de réduction"}
                            }
                        },
                        {
                            "title": "From 7–8 visits",
                            "body": "Free tour",
                            "translations": {
                                "ESP": {"title": "Desde 7-8 visitas", "body": "Visita gratuita"},
                                "FRA": {"title": "À partir de 7-8 visites", "body": "Visite gratuite"}
                            }
                        }
                    ]
                },
                "newsletter": {
                    "title": "Newsletter Subscription",
                    "subtitle": "Subscribe to our Newsletter to receive our last news and updates",
                    "translations": {
                        "ESP": {
                            "title": "Suscripción al boletín",
                            "subtitle": "Suscríbase a nuestro boletín para recibir nuestras últimas noticias y actualizaciones"
                        },
                        "FRA": {
                            "title": "Inscription à la Newsletter",
                            "subtitle": "Abonnez-vous à notre newsletter pour recevoir nos dernières nouvelles et mises à jour"
                        }
                    }
                }
            }
        },
        "global-header": {
            "title": "Global Header",
            "sections": {
                "marquee": {
                    "title": "CURATED ARCHITECTURAL JOURNEYS DESIGNED BY ARCHITECTS FOR PASSIONATE TRAVELERS",
                    "subtitle": None,
                    "body": None,
                    "translations": {
                        "ESP": {"title": "VIAJES ARQUITECTÓNICOS SELECCIONADOS Y DISEÑADOS POR ARQUITECTOS PARA VIAJEROS APASIONADOS"},
                        "FRA": {"title": "VOYAGES ARCHITECTURAUX SÉLECTIONNÉS ET CONÇUS PAR DES ARCHITECTES POUR DES VOYAGEURS PASSIONNÉS"}
                    }
                }
            }
        },
        "global-footer": {
            "title": "Global Footer",
            "sections": {
                "copyright": {
                    "title": "© 2026 Artchitectours Travel. All rights reserved. Live the Architecture.",
                    "subtitle": None,
                    "body": None,
                    "translations": {
                        "ESP": {"title": "© 2026 Viajes Artchitectours. Reservados todos los derechos. Viva la Arquitectura."},
                        "FRA": {"title": "© 2026 Voyages Artchitectours. Tous droits réservés. Vivez l'Architecture."}
                    }
                }
            }
        }
    }

    # 1. Seed pages and sections
    for page_slug, page_data in PAGES_DATA.items():
        page = db.query(models.CmsPage).filter_by(slug=page_slug).first()
        if not page:
            page = models.CmsPage(slug=page_slug, title=page_data["title"])
            db.add(page)
            db.commit()
            print(f"Created page: {page_slug}")

        for sec_key, sec_data in page_data["sections"].items():
            sec = db.query(models.CmsSection).filter_by(page_id=page.id, section_key=sec_key).first()
            if not sec:
                sec = models.CmsSection(
                    page_id=page.id,
                    section_key=sec_key,
                    title=sec_data.get("title"),
                    subtitle=sec_data.get("subtitle"),
                    body=sec_data.get("body"),
                    image_url=sec_data.get("image_url")
                )
                db.add(sec)
                db.commit()
                print(f"  Created section: {sec_key}")
            else:
                # Update existing section fields to ensure we don't have None values where default content should be
                sec.title = sec_data.get("title")
                sec.subtitle = sec_data.get("subtitle")
                sec.body = sec_data.get("body")
                if sec_data.get("image_url"):
                    sec.image_url = sec_data["image_url"]
                db.commit()

            # Seed translations for section (ENG, ESP, FRA)
            # ENG
            eng_trans = db.query(models.CmsSectionTranslation).filter_by(section_id=sec.id, language="ENG").first()
            if not eng_trans:
                db.add(models.CmsSectionTranslation(
                    section_id=sec.id,
                    language="ENG",
                    title=sec.title,
                    subtitle=sec.subtitle,
                    body=sec.body,
                    image_url=sec.image_url
                ))
            else:
                eng_trans.title = sec.title
                eng_trans.subtitle = sec.subtitle
                eng_trans.body = sec.body
                eng_trans.image_url = sec.image_url
            
            # ESP, FRA
            translations_map = sec_data.get("translations") or {}
            for lang, values in translations_map.items():
                lang_trans = db.query(models.CmsSectionTranslation).filter_by(section_id=sec.id, language=lang).first()
                if not lang_trans:
                    db.add(models.CmsSectionTranslation(
                        section_id=sec.id,
                        language=lang,
                        title=values.get("title", sec.title),
                        subtitle=values.get("subtitle", sec.subtitle),
                        body=values.get("body", sec.body),
                        image_url=sec.image_url
                    ))
                else:
                    lang_trans.title = values.get("title", sec.title)
                    lang_trans.subtitle = values.get("subtitle", sec.subtitle)
                    lang_trans.body = values.get("body", sec.body)
                    lang_trans.image_url = sec.image_url
            db.commit()

            # Seed section items if any
            if "items" in sec_data:
                for idx, item_data in enumerate(sec_data["items"]):
                    # Find item by title or link_url
                    item = None
                    if item_data.get("link_url"):
                        item = db.query(models.CmsSectionItem).filter_by(section_id=sec.id, link_url=item_data["link_url"]).first()
                    if not item:
                        item = db.query(models.CmsSectionItem).filter_by(section_id=sec.id, title=item_data["title"]).first()
                    
                    if not item:
                        item = models.CmsSectionItem(
                            section_id=sec.id,
                            title=item_data["title"],
                            subtitle=item_data.get("subtitle"),
                            body=item_data.get("body"),
                            image_url=item_data.get("image_url"),
                            link_url=item_data.get("link_url"),
                            sort_order=idx
                        )
                        db.add(item)
                        db.commit()
                        print(f"    Created item: {item.title}")
                    else:
                        item.title = item_data["title"]
                        item.subtitle = item_data.get("subtitle")
                        item.body = item_data.get("body")
                        item.link_url = item_data.get("link_url")
                        item.sort_order = idx
                        db.commit()

                    # Seed translations for item (ENG, ESP, FRA)
                    eng_it_trans = db.query(models.CmsSectionItemTranslation).filter_by(item_id=item.id, language="ENG").first()
                    if not eng_it_trans:
                        db.add(models.CmsSectionItemTranslation(
                            item_id=item.id,
                            language="ENG",
                            title=item.title,
                            subtitle=item.subtitle,
                            body=item.body,
                            image_url=item.image_url,
                            link_url=item.link_url
                        ))
                    else:
                        eng_it_trans.title = item.title
                        eng_it_trans.subtitle = item.subtitle
                        eng_it_trans.body = item.body
                        eng_it_trans.image_url = item.image_url
                        eng_it_trans.link_url = item.link_url

                    for lang, values in item_data.get("translations", {}).items():
                        lang_it_trans = db.query(models.CmsSectionItemTranslation).filter_by(item_id=item.id, language=lang).first()
                        if not lang_it_trans:
                            db.add(models.CmsSectionItemTranslation(
                                item_id=item.id,
                                language=lang,
                                title=values.get("title", item.title),
                                subtitle=values.get("subtitle", item.subtitle),
                                body=values.get("body", item.body),
                                image_url=item.image_url,
                                link_url=item.link_url
                            ))
                        else:
                            lang_it_trans.title = values.get("title", item.title)
                            lang_it_trans.subtitle = values.get("subtitle", item.subtitle)
                            lang_it_trans.body = values.get("body", item.body)
                            lang_it_trans.image_url = item.image_url
                            lang_it_trans.link_url = item.link_url
                    db.commit()

    print("\nSUCCESS: Seeding / population of Trips CMS pages completed successfully!")

except Exception as e:
    print(f"\nERROR: {e}")
    traceback.print_exc()
    db.rollback()
    sys.exit(1)
finally:
    db.close()
