"""Static seed fixtures for tours_service.

DESTINATIONS is intentionally trimmed to 10 representative cities (down from the
original ~96) for a lighter dev/demo dataset. Includes every slug referenced by
FEATURED_SLUGS in architectural-canvas/src/routes/index.tsx and tours.tsx so those
pages keep working. CONTINENT_BY_COUNTRY is left as the full map — seed_geography()
only looks up entries for countries actually present in DESTINATIONS.
"""

DESTINATIONS: list[dict] = [{'slug': 'barcelona',
  'name': 'Barcelona',
  'country': 'Spain',
  'image_url': '/src/assets/destinations/barcelona.jpg',
  'description': 'Benchmark Urbanism & Smart City Barcelona is nowadays one of the most active '
                 'cultural centres in the world! A cosmopolitan city that attracts crowds due to '
                 'its diversity. Culture…',
  'source_url': 'https://www.artchitectours.com/tour/barcelona-tours/'},
 {'slug': 'buenos-aires',
  'name': 'Buenos Aires',
  'country': 'Argentina',
  'image_url': '/src/assets/destinations/buenos-aires.jpg',
  'description': 'Buenos Aires, the capital of Argentina, is one of the most important tourist '
                 'destinations in the world, which, together with its infrastructure, makes it one '
                 'of the most important cosmopolitan cities in America. It is called “The Paris of '
                 'America” and the most European metropolis in Latin America — along its history '
                 'the city has welcomed migration waves from various European countries, from '
                 "which it has absorbed several influences. The city's architecture presents a mix "
                 'of diverse periods and styles: Spanish colonial, neo-classical, modern and '
                 'contemporary architecture. Puerto Madero and unique buildings such as the '
                 'Planetario (Galileo Galilei), Banco de Londres and the National Library '
                 '(Clorindo Testa), MALBA (Gastón Atelman, Martín Fourcade and Alfredo Tapia), the '
                 'República Building and Repsol YPF (César Pelli) and Banco Ciudad (Norman Foster) '
                 'can all be included in the tour.',
  'source_url': 'https://www.artchitectours.com/tour/tours-in-buenos-aires/'},
 {'slug': 'chicago',
  'name': 'Chicago',
  'country': 'United States',
  'image_url': '/src/assets/destinations/chicago.jpg',
  'description': 'The city of the wind and the contemporary Chicago, the third largest city in the '
                 'United States, has a cosmopolitan center offering a variety of entertainment, '
                 'art and culture…',
  'source_url': 'https://www.artchitectours.com/tour/tours-in-chicago/'},
 {'slug': 'copenhagen',
  'name': 'Copenhagen',
  'country': 'Denmark',
  'image_url': '/src/assets/destinations/copenhagen.jpg',
  'description': "Copenhagen is Denmark's capital, situated on the shores of the cold Baltic Sea; "
                 "it attracts visitors thanks to its port's activity, the great variety of "
                 'cultural attractions and also its gastronomy. Despite being the largest city in '
                 'Denmark, it is relatively small and pleasant, human in scale — different from '
                 'other great European metropolises. In 2023 it was awarded World Capital of '
                 'Architecture by the UIA and UNESCO. Alongside the colorful historical '
                 'architecture of Nyhavn and the medieval Frederiksstaden, Copenhagen has an '
                 'assortment of significant avant-garde architecture, with recent works by Danish '
                 'and international architects such as the Sampension Headquarters, the Royal '
                 'Playhouse, the National Aquarium, the Black Diamond, the Maritime Museum and the '
                 'Royal Danish Opera House.',
  'source_url': 'https://www.artchitectours.com/tour/tours-in-copenhagen/'},
 {'slug': 'milan',
  'name': 'Milan',
  'country': 'Italy',
  'image_url': '/src/assets/destinations/milan.jpg',
  'description': 'Milan, capital of Lombardy, is a city steeped in history everywhere — from the '
                 'Roman colony of San Lorenzo, through the Paleochristian basilicas of '
                 "Sant'Ambrogio, San Nazaro in Brolo, San Simpliciano and Sant'Eustorgio (which "
                 'still stand today), to the modern and contemporary constructions built during '
                 'the wave of architectural activity around Expo 2015. Milan has important '
                 'ambassadors in the world of architecture such as Massimiliano Fuksas and Renzo '
                 'Piano, with works by architects of all nationalities including the Porta Nuova '
                 'business district, the CityLife district, the new Università Bocconi building '
                 'and the Fondazione Prada Museum of contemporary art — an architectural center in '
                 'full boil that must not be missed.',
  'source_url': 'https://www.artchitectours.com/tour/tours-in-milan/'},
 {'slug': 'oslo',
  'name': 'Oslo',
  'country': 'Norway',
  'image_url': '/src/assets/destinations/oslo.jpg',
  'description': 'Oslo, the capital of Norway, has a very diverse architecture and is undergoing '
                 "new urban and architectural development. In 2008 the city's new urban vision was "
                 'presented with the award-winning Oslo Opera House, the remodeling of the sea '
                 'front, the Munch/Stenersen museum and the new Deichman Library — a milestone '
                 'that began a new architectural era, alongside the Oslo Architecture Triennale, '
                 'the largest architectural festival in the north. A must-see is the Astrup '
                 'Fearnley Museum of Modern Art designed by Renzo Piano in the Tjuvnholmen '
                 'district, along with the Mortensrud church by Jensen & Skodvin Architects, the '
                 'Norwegian Center for Design and Architecture, and the Vulkan district with its '
                 'sustainable architecture.',
  'source_url': 'https://www.artchitectours.com/tour/tours-in-oslo/'},
 {'slug': 'tokyo',
  'name': 'Tokyo',
  'country': 'Japan',
  'image_url': '/src/assets/destinations/tokyo.jpg',
  'description': 'Tokyo is the ultramodern capital of Japan. Most of its buildings are modern and '
                 'contemporary, which, along with its characteristic neon and crowded streets, '
                 'gives the city the look of the true city of tomorrow. Among its most iconic '
                 "buildings are the Tokyo Skytree, Tokyo Tower, Rainbow Bridge, Kenzo Tange's "
                 'National Yoyogi Gym, the Tokyo Metropolitan Government Building, Tokyo Big '
                 'Sight, the Asahi Beer Hall designed by Philippe Starck, and the International '
                 'Forum of Tokyo by Rafael Viñoly, among many others — impressive examples of the '
                 "creativity architects have shown adapting to the city's very high density. All "
                 'of this makes Tokyo a great destination for lovers of the most avant-garde '
                 'constructions.',
  'source_url': 'https://www.artchitectours.com/tour/tours-in-tokyo/'},
 {'slug': 'london',
  'name': 'London',
  'country': 'United Kingdom',
  'image_url': '/src/assets/destinations/london.jpg',
  'description': 'Tradition and modernity London is a great capital in which there is always new '
                 'things to discover. With its Victorian-style dwellings and Tudor-style buildings '
                 'such as the Tower of…',
  'source_url': 'https://www.artchitectours.com/tour/london-tours/'},
 {'slug': 'paris',
  'name': 'Paris',
  'country': 'France',
  'image_url': '/src/assets/destinations/paris.jpg',
  'description': 'The architecture that never ends Paris, the great metropolis of France is '
                 'undoubtedly one of the most beautiful cities in the world and this is partly due '
                 'to the…',
  'source_url': 'https://www.artchitectours.com/tour/architecture-tours-paris/'},
 {'slug': 'new-york',
  'name': 'New York',
  'country': 'United States',
  'image_url': '/src/assets/destinations/new-york.jpg',
  'description': 'The Big Apple from the High New York is one of the great cities offered by the '
                 'United States. Known for its numerous appearances on the big screen…',
  'source_url': 'https://www.artchitectours.com/tour/new-york-tours/'}]

CONTINENT_BY_COUNTRY: dict[str, str] = {'Austria': 'Europe',
 'Belgium': 'Europe',
 'Czech Republic': 'Europe',
 'Denmark': 'Europe',
 'Finland': 'Europe',
 'France': 'Europe',
 'Georgia': 'Europe',
 'Germany': 'Europe',
 'Greece': 'Europe',
 'Hungary': 'Europe',
 'Italy': 'Europe',
 'Latvia': 'Europe',
 'Lithuania': 'Europe',
 'Netherlands': 'Europe',
 'Norway': 'Europe',
 'Poland': 'Europe',
 'Portugal': 'Europe',
 'Russia': 'Europe',
 'Slovenia': 'Europe',
 'Spain': 'Europe',
 'Sweden': 'Europe',
 'Switzerland': 'Europe',
 'Turkey': 'Europe',
 'United Kingdom': 'Europe',
 'China': 'Asia',
 'Hong Kong SAR': 'Asia',
 'India': 'Asia',
 'Indonesia': 'Asia',
 'Japan': 'Asia',
 'Malaysia': 'Asia',
 'Singapore': 'Asia',
 'South Korea': 'Asia',
 'Thailand': 'Asia',
 'Azerbaijan': 'Middle East',
 'Bahrain': 'Middle East',
 'Iran': 'Middle East',
 'Qatar': 'Middle East',
 'Morocco': 'Africa',
 'Canada': 'North & Central America',
 'Cuba': 'North & Central America',
 'Mexico': 'North & Central America',
 'Panama': 'North & Central America',
 'United States': 'North & Central America',
 'Argentina': 'South America',
 'Brazil': 'South America',
 'Chile': 'South America',
 'Colombia': 'South America',
 'Peru': 'South America',
 'Uruguay': 'South America',
 'Venezuela': 'South America',
 'Australia': 'Oceania'}
