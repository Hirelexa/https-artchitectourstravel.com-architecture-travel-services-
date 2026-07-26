import sys
import os
import datetime
import importlib
from urllib.parse import quote_plus
import dotenv

# Ensure backend root is in sys.path
sys.path.insert(0, os.getcwd())
dotenv.load_dotenv()

# ---------------------------------------------------------------------------
# Static Data Fixtures
# ---------------------------------------------------------------------------

DESTINATIONS = [
    {
        "slug": "barcelona",
        "name": "Barcelona",
        "country": "Spain",
        "image_url": "https://images.unsplash.com/photo-1539037116277-4db20889f2d4?w=800&auto=format&fit=crop",
        "description": "Benchmark Urbanism & Smart City Barcelona is nowadays one of the most active cultural centres in the world! A cosmopolitan city that attracts crowds due to its diversity. Culture…",
        "source_url": "https://www.artchitectours.com/tour/barcelona-tours/",
    },
    {
        "slug": "buenos-aires",
        "name": "Buenos Aires",
        "country": "Argentina",
        "image_url": "https://images.unsplash.com/photo-1589909202802-8f4aadce1849?w=800&auto=format&fit=crop",
        "description": "Buenos Aires, the capital of Argentina, is one of the most important tourist destinations in the world, which, together with its infrastructure, makes it one of the most important cosmopolitan cities in America. It is called “The Paris of America” and the most European metropolis in Latin America — along its history the city has welcomed migration waves from various European countries, from which it has absorbed several influences. The city's architecture presents a mix of diverse periods and styles: Spanish colonial, neo-classical, modern and contemporary architecture. Puerto Madero and unique buildings such as the Planetario (Galileo Galilei), Banco de Londres and the National Library (Clorindo Testa), MALBA (Gastón Atelman, Martín Fourcade and Alfredo Tapia), the República Building and Repsol YPF (César Pelli) and Banco Ciudad (Norman Foster) can all be included in the tour.",
        "source_url": "https://www.artchitectours.com/tour/tours-in-buenos-aires/",
    },
    {
        "slug": "chicago",
        "name": "Chicago",
        "country": "United States",
        "image_url": "https://images.unsplash.com/photo-1477959858617-67f30ac4ce09?w=800&auto=format&fit=crop",
        "description": "The city of the wind and the contemporary Chicago, the third largest city in the United States, has a cosmopolitan center offering a variety of entertainment, art and culture…",
        "source_url": "https://www.artchitectours.com/tour/tours-in-chicago/",
    },
    {
        "slug": "copenhagen",
        "name": "Copenhagen",
        "country": "Denmark",
        "image_url": "https://images.unsplash.com/photo-1513622470522-26c3c8a854bc?w=800&auto=format&fit=crop",
        "description": "Copenhagen is Denmark's capital, situated on the shores of the cold Baltic Sea; it attracts visitors thanks to its port's activity, the great variety of cultural attractions and also its gastronomy. Despite being the largest city in Denmark, it is relatively small and pleasant, human in scale — different from other great European metropolises. In 2023 it was awarded World Capital of Architecture by the UIA and UNESCO. Alongside the colorful historical architecture of Nyhavn and the medieval Frederiksstaden, Copenhagen has an assortment of significant avant-garde architecture, with recent works by Danish and international architects such as the Sampension Headquarters, the Royal Playhouse, the National Aquarium, the Black Diamond, the Maritime Museum and the Royal Danish Opera House.",
        "source_url": "https://www.artchitectours.com/tour/tours-in-copenhagen/",
    },
    {
        "slug": "milan",
        "name": "Milan",
        "country": "Italy",
        "image_url": "https://images.unsplash.com/photo-1520440229-6469a149ac59?w=800&auto=format&fit=crop",
        "description": "Milan, capital of Lombardy, is a city steeped in history everywhere — from the Roman colony of San Lorenzo, through the Paleochristian basilicas of Sant'Ambrogio, San Nazaro in Brolo, San Simpliciano and Sant'Eustorgio (which still stand today), to the modern and contemporary constructions built during the wave of architectural activity around Expo 2015. Milan has important ambassadors in the world of architecture such as Massimiliano Fuksas and Renzo Piano, with works by architects of all nationalities including the Porta Nuova business district, the CityLife district, the new Università Bocconi building and the Fondazione Prada Museum of contemporary art — an architectural center in full boil that must not be missed.",
        "source_url": "https://www.artchitectours.com/tour/tours-in-milan/",
    },
    {
        "slug": "oslo",
        "name": "Oslo",
        "country": "Norway",
        "image_url": "https://images.unsplash.com/photo-1588870995846-f4ffbc3d280a?w=800&auto=format&fit=crop",
        "description": "Oslo, the capital of Norway, has a very diverse architecture and is undergoing new urban and architectural development. In 2008 the city's new urban vision was presented with the award-winning Oslo Opera House, the remodeling of the sea front, the Munch/Stenersen museum and the new Deichman Library — a milestone that began a new architectural era, alongside the Oslo Architecture Triennale, the largest architectural festival in the north. A must-see is the Astrup Fearnley Museum of Modern Art designed by Renzo Piano in the Tjuvnholmen district, along with the Mortensrud church by Jensen & Skodvin Architects, the Norwegian Center for Design and Architecture, and the Vulkan district with its sustainable architecture.",
        "source_url": "https://www.artchitectours.com/tour/tours-in-oslo/",
    },
    {
        "slug": "tokyo",
        "name": "Tokyo",
        "country": "Japan",
        "image_url": "https://images.unsplash.com/photo-1503899036084-c55cdd92da26?w=800&auto=format&fit=crop",
        "description": "Tokyo is the ultramodern capital of Japan. Most of its buildings are modern and contemporary, which, along with its characteristic neon and crowded streets, gives the city the look of the true city of tomorrow. Among its most iconic buildings are the Tokyo Skytree, Tokyo Tower, Rainbow Bridge, Kenzo Tange's National Yoyogi Gym, the Tokyo Metropolitan Government Building, Tokyo Big Sight, the Asahi Beer Hall designed by Philippe Starck, and the International Forum of Tokyo by Rafael Viñoly, among many others — impressive examples of the creativity architects have shown adapting to the city's very high density. All of this makes Tokyo a great destination for lovers of the most avant-garde constructions.",
        "source_url": "https://www.artchitectours.com/tour/tours-in-tokyo/",
    },
    {
        "slug": "london",
        "name": "London",
        "country": "United Kingdom",
        "image_url": "https://images.unsplash.com/photo-1513635269975-59663e0ac1ad?w=800&auto=format&fit=crop",
        "description": "Tradition and modernity London is a great capital in which there is always new things to discover. With its Victorian-style dwellings and Tudor-style buildings such as the Tower of…",
        "source_url": "https://www.artchitectours.com/tour/london-tours/",
    },
    {
        "slug": "paris",
        "name": "Paris",
        "country": "France",
        "image_url": "https://images.unsplash.com/photo-1502602898657-3e91760cbb34?w=800&auto=format&fit=crop",
        "description": "The architecture that never ends Paris, the great metropolis of France is undoubtedly one of the most beautiful cities in the world and this is partly due to the…",
        "source_url": "https://www.artchitectours.com/tour/architecture-tours-paris/",
    },
    {
        "slug": "new-york",
        "name": "New York",
        "country": "United States",
        "image_url": "https://images.unsplash.com/photo-1496442226666-8d4d0e62e6e9?w=800&auto=format&fit=crop",
        "description": "The Big Apple from the High New York is one of the great cities offered by the United States. Known for its numerous appearances on the big screen…",
        "source_url": "https://www.artchitectours.com/tour/new-york-tours/",
    },
]

CONTINENT_BY_COUNTRY = {
    "Austria": "Europe",
    "Belgium": "Europe",
    "Czech Republic": "Europe",
    "Denmark": "Europe",
    "Finland": "Europe",
    "France": "Europe",
    "Georgia": "Europe",
    "Germany": "Europe",
    "Greece": "Europe",
    "Hungary": "Europe",
    "Italy": "Europe",
    "Latvia": "Europe",
    "Lithuania": "Europe",
    "Netherlands": "Europe",
    "Norway": "Europe",
    "Poland": "Europe",
    "Portugal": "Europe",
    "Russia": "Europe",
    "Slovenia": "Europe",
    "Spain": "Europe",
    "Sweden": "Europe",
    "Switzerland": "Europe",
    "Turkey": "Europe",
    "United Kingdom": "Europe",
    "China": "Asia",
    "Hong Kong SAR": "Asia",
    "India": "Asia",
    "Indonesia": "Asia",
    "Japan": "Asia",
    "Malaysia": "Asia",
    "Singapore": "Asia",
    "South Korea": "Asia",
    "Thailand": "Asia",
    "Azerbaijan": "Middle East",
    "Bahrain": "Middle East",
    "Iran": "Middle East",
    "Qatar": "Middle East",
    "Morocco": "Africa",
    "Canada": "North & Central America",
    "Cuba": "North & Central America",
    "Mexico": "North & Central America",
    "Panama": "North & Central America",
    "United States": "North & Central America",
    "Argentina": "South America",
    "Brazil": "South America",
    "Chile": "South America",
    "Colombia": "South America",
    "Peru": "South America",
    "Uruguay": "South America",
    "Venezuela": "South America",
    "Australia": "Oceania",
}

REVIEWS = [
    (
        "Congress",
        "Barcelona",
        "Senior Director, AIA Meetings",
        "Thank you so much for making the CAE Conference in Barcelona so enjoyable and smooth. "
        "We could not have done it without you. You really helped me get up to speed quickly, and "
        "made the event meaningful and enjoyable for our attendees.",
    ),
    (
        "Congress",
        "London",
        "Senior Manager, Intbau U.K.",
        "Huge thanks to all of you for your fantastic work last week in London. It was a pleasure "
        "to collaborate with you again. A big improvement on last year's Congress, thanks to your efforts.",
    ),
    (
        "Study trip",
        "Madrid",
        "Ms Nadine Smeyers, Transportation Research Institute (IMOB), Hasselt University",
        "I would really like to thank you for preparing our study visit and presenting us through "
        "Madrid Río park and the M30 control centre. We really enjoyed it and so did our students — "
        "we are thinking of revisiting Madrid for our study visit in future years.",
    ),
    (
        "Workshop",
        "Barcelona",
        "Consultancy, German Firm",
        "Thank you for your workshop last week, we had a large group of 160 people and you did a "
        "great job with conceptualization, planning, logistics and then performing at the park in "
        "front of Sagrada Família — congratulations to all 4 architect-guides.",
    ),
    (
        "Seminar",
        "Málaga",
        "Administrasjonssjef, SPIR (Norway)",
        "We would like to thank you for organizing our study trip. We had a great time — nice "
        "guides, nice program and restaurants. We will gladly recommend you to other companies.",
    ),
    (
        "Seminar",
        "Barcelona",
        "IESE Continuous Education",
        "The feedback was great — from participants, the client and us! The session worked really "
        "well and was interesting. I also really liked our guide, she was very engaging. Thank you again!",
    ),
]

TESTIMONIALS = [
    (
        "talks",
        "I would really like to thank you, as well as Ms. Concha, very much for preparing our study "
        "visit and presenting us through Madrid Río park and the M30 control centre last week. We "
        "really enjoyed it and so did our students.",
        "Ms Nadine Smeyers — Transportation Research Institute (IMOB), Hasselt University",
    ),
    (
        "talks",
        "Te escribo para agradecerte por todo el trabajo que habéis hecho en este grupo! El cliente "
        "y el grupo estaban muy contentos y satisfechos de la visita, ¡Natalia ha sido perfecta!",
        "Destination Management Company — Chile",
    ),
    (
        "workshops",
        "Thank you for your workshop last week, we had a large group of 160 people and you did a "
        "great job with conceptualization, planning, logistics and then performing at the park in "
        "front of Sagrada Família creating those 3 models by groups under the Barcelona sun… "
        "fantastic… and thanks for the umbrellas!! The interior special visit to Sagrada Família "
        "combined excellently, congratulations to all 4 architect-guides.",
        "Workshop in Barcelona — Consultancy, German Firm",
    ),
    (
        "events",
        "Muchas gracias por el buen servicio que nos diste en la fira. Me parece muy interesante "
        "que ofrezcan turismo de arquitectura.",
        "Jesús Campos Ángeles, General Manager — Hydrex Ingenieros SAC",
    ),
    (
        "events",
        "Les visites que vam fer ens van agradar molt. Us felicito per la iniciativa, la bona tria "
        "dels edificis i la professionalitat de tot l'equip.",
        "Pich-Aguilera Studio — Construmat",
    ),
    (
        "events",
        "Pues ya regresando de la convención en USA. Nada mas darte las gracias porque todo salió "
        "perfecto. Sin contratiempos y la verdad los chicos quedaron fascinados, realmente superó "
        "las expectativas de varios.",
        "Profesor de Arquitectura — Univ. Anáhuac México",
    ),
    (
        "events",
        "Nous sommes bien rentrés, avec regrets de quitter cette ville fascinante Berlin. Je voulais "
        "une fois de plus te remercier de dire combien nous avions apprécié ces deux jours de "
        "séminaire avec ton assistance, le groupe était ravi.",
        "Client — Berlin seminar",
    ),
]

BLOG_POSTS = [
    (
        "Why travelling with a group of architects changes the way you see architecture",
        "/src/assets/blog/group-architects.jpg",
        "Essay",
        "https://www.artchitectours.com/group-architecture-trip-benefits/",
    ),
    (
        "This is how our journey through the South of France unfolded: from the Cité Radieuse to Château La Coste",
        "/src/assets/blog/south-of-france.jpg",
        "Journal",
        "https://www.artchitectours.com/architecture-journey-south-france-may-2026/",
    ),
    (
        "Architecture trip to China: beyond tourist tours, closer to real architecture",
        "/src/assets/blog/china-real-architecture.jpg",
        "Journal",
        "https://www.artchitectours.com/architecture-trip-china-beyond-tourism/",
    ),
    (
        "The best time to travel to China if you are interested in architecture: why October makes all the difference",
        "/src/assets/blog/china-best-time.jpg",
        "Guide",
        "https://www.artchitectours.com/best-time-visit-china-architecture-october/",
    ),
    (
        "Alvar Aalto: the master of Nordic architecture and his legacy in Finland",
        "/src/assets/blog/alvar-aalto.jpg",
        "History",
        "https://www.artchitectours.com/alvar-aalto-architecture-finland-legacy/",
    ),
    (
        "Book your architecture tour in Berlin: the city that reinvented itself through design and urban renewal",
        "/src/assets/blog/berlin.jpg",
        "Guide",
        "https://www.artchitectours.com/berlin-architecture-tour-urban-renewal/",
    ),
]

TOUR_NEWS = [
    (
        "https://www.artchitectours.com/wp-content/uploads/2026/07/arquitectura-sevilla-leer-ciudad-arquitectura-1056-1200x675-1.jpg",
        "How to read the city of Seville through its architecture",
        """Some cities can be explained through one dominant style. And then there is Seville. As Mike Mense, former president of the AIA and a frequent traveller on our tours, aptly noted: “Seville is a place that demonstrates the irrelevance of style. Style after style coexist and are admired equally here.” Understanding the architecture of Seville means entering a story of confluence, of extraordinary cultural hybridisation, where the Mediterranean and the Atlantic meet.

To truly read this city, it is not enough to look at its façades; we need to understand the layers of history that overlap in its streets, from ancient Roman Hispalis to the most avant-garde projects of the twenty-first century. If you have already discovered how tradition and modernity coexist in Seville, this article will take you one step further.

The weight of history: from Al-Andalus to the New World
Seville’s architectural identity is deeply marked by two major historical milestones. The first is the presence of Islamic culture for more than eight centuries. Al-Andalus did not only leave monuments behind, but also a way of understanding space: the inner courtyard, the sound of water, protective shade, and the latticework that filters the dazzling southern light. All of this can be explored in depth through the Islamic, Renaissance, and colonial architecture tour of Seville, which traces this cultural blending in all its richness.

The second great milestone was the arrival of Europeans in America in 1492, which made Seville the exclusive port for trade with the American continent and, therefore, the “capital towards the New World”: the first city to operate on a truly global scale. Much of the monumental heritage we admire today, such as the Gothic Cathedral, the Royal Alcázars, and the Archive of the Indies, already existed before that moment or was being built in parallel. It was precisely the wealth accumulated during the centuries of commercial splendour that allowed these landmarks to be expanded and consolidated. Today, these three jewels are listed as UNESCO World Heritage Sites:

The Cathedral: the largest Gothic church in the world, built on the site of the former Great Mosque.

The Royal Alcázars: a constantly evolving palace that summarises the transition from Mudéjar art to the Renaissance.

The Archive of the Indies: the former merchants’ exchange, a masterpiece of Spanish Renaissance architecture that Rafael Moneo himself considers one of the three essential works in history.

Alongside these giants, Seville is home to fascinating palaces such as the Palacio de las Dueñas and Casa de Pilatos, as well as former merchants’ houses such as Casa Salinas.

The architecture of the senses
But Seville is not only about monumentality. Above all, it is a sensory experience: soundscapes of water, mysterious gardens, whitewashed walls forming urban labyrinths, and courtyards that act as climatic oases. It is precisely this sensory dimension of architecture that Swiss architect Peter Zumthor defends in his reflection on quality:

“What do we mean when we speak of architectural quality? Quality in architecture does not mean being included in architectural guides or histories of architecture that feature my work in this or that publication. For me, quality architecture is generated when a building manages to move me.”

— Peter Zumthor, Thinking Architecture

This capacity to move us, which Zumthor formulates as a universal principle, finds especially fertile ground in Seville. For centuries, the city has been building spaces that are not only seen, but felt: the half-light of an inner courtyard, the coolness of a fountain, the texture of a tile under the midday sun. Seville also knows how to integrate nature into the city in an extraordinary way, something that can be discovered through the other ecologies and public space tour, dedicated to its gardens, orchards, and urban landscapes.

The contemporary dialogue
Far from being anchored in the past, the city has managed to integrate modernity with striking naturalness. Contemporary architecture in Seville is deeply rooted in the city’s exuberant character. Walking through its streets, we can find works by leading international figures such as Richard Rogers, Santiago Calatrava, César Pelli, and the Miralles-Tagliabue studio. Alongside them, highly prestigious local architects such as Cruz y Ortiz and Guillermo Vázquez Consuegra have redefined key spaces in the city. If you want to see how these masters enter into dialogue with the historical legacy, the Contemporary Architecture I: Dialogues with the Past tour is the ideal starting point.

In addition, a new generation of local studios, such as Sol89 and Af6, is captivating international critics by designing with economy and precision, creating architecture that is delicate, meaningful, and, once again, made for the senses. And for those who want to explore the city’s most experimental side, the Isla de la Cartuja brings together some of Seville’s boldest contemporary interventions.

Discover Seville your way
The best way to decipher this complex urban palimpsest is to walk through it with expert eyes. At Artchitectours, we do not offer standardised routes; we believe that every group has unique interests. That is why all our architecture tours in Seville are tailor-made. If you are wondering why it is worth having a specialised guide, you will find the answer in this article on why choosing an expert architecture guide makes all the difference.

We invite you to discover the material substance of our places. Welcome to Seville and its architectures of the senses.""",
        "https://www.artchitectours.com/seville-architecture-tour-read-the-city/",
    ),
    (
        "https://www.artchitectours.com/wp-content/uploads/2026/07/viaje-de-arquitectura-en-grupo-1200x900-1.jpeg",
        "Why travelling with a group of architects changes the way you see architecture",
        """Some journeys are measured in kilometres, while others are measured in perspectives. Standing in front of a masterpiece can be overwhelming. But what happens when you observe that same work surrounded by dozens of professional peers? The short answer: everything changes. Taking part in a group architecture trip is not just about sharing a bus or an itinerary; it is about multiplying the ways of looking at, understanding, and experiencing space.

Recently, we had the privilege of organising a very special expedition: 48 architects from COAG, the Official College of Architects of Galicia, with participants from the Pontevedra, Ourense, Vigo, A Coruña, and Santiago de Compostela delegations, travelling through Finland in the footsteps of Alvar, Aino, and Elissa Aalto. An experience that even made it into the pages of La Voz de Galicia. Ten intense days, filled with Nordic light, curved wood, and, above all, a professional and human exchange that exceeded all expectations.

Through their own words, we want to explore why this way of travelling becomes a transformative experience that goes far beyond conventional tourism.

The richness of shared perspectives
Architecture is never one-directional. A building speaks to you of structure, light, materiality, and social context. It is impossible to grasp all its nuances alone. This is where the magic of the group comes into play.

María G., one of the architects who took part in the Finnish expedition, sums it up perfectly:

“From a professional point of view, it was especially enriching to visit and analyse such significant projects in situ, within a group of architects with different perspectives, which made the exchange extremely interesting. On a personal level, the atmosphere was fantastic and we enjoyed it very much.”

— María G., participant in the Finland trip, June 2026

That is the key: “different perspectives”. While one person focuses on the resolution of a construction detail at Paimio Sanatorium, another analyses the spatial fluidity of Villa Mairea, and a third reflects on the landscape integration at Säynätsalo. Debate arises naturally, in situ, turning each visit into a collaborative masterclass""",
        "https://www.artchitectours.com/group-architecture-trip-benefits/",
    ),
    (
        "https://www.artchitectours.com/wp-content/uploads/2026/07/tour-arquitectura-madrid-descubrir-transformacion-urbana-ciudad-1056-1200x675-1.jpg",
        "Architecture tour in Madrid: how to discover the city’s great urban transformation",
        """Madrid is a city that never stands still. Dense, vibrant, and deeply cosmopolitan, Spain’s capital is a living laboratory where imperial history exists side by side with the boldest avant-garde. Taking an architecture tour in Madrid is not simply about seeing beautiful buildings; it is about reading the diary of a metropolis in constant transformation.

If you are already familiar with the architecture tours in Madrid offered by Artchitectours, this article will help you understand the context that makes each route a unique experience.

In recent decades, the city has undergone a radical metamorphosis. It has moved beyond its identity as a royal and administrative capital to become a global benchmark for urban regeneration, sustainability, and contemporary design. A transformation comparable, in scale and ambition, to that experienced by other European capitals such as Lisbon or the cities of Northern Europe.

From imperial capital to contemporary metropolis
To understand Madrid today, we need to look back. Recovered from Muslim rule in the eleventh century, its true turning point came in the sixteenth century, when it became the administrative centre of a vast empire. That imperial status left a monumental imprint that still structures the heart of the city today.

The exploration of this historic Madrid finds its best expression in the city centre tour, between two palaces, which connects architecture, art, and history in a single itinerary.

However, today’s Madrid is the result of overlapping layers. Walking through its streets, Baroque and Neoclassical heritage enters into direct dialogue with the work of the great Spanish masters of the twentieth and twenty-first centuries, as well as with the most relevant international names on the contemporary scene. For those who want to explore this coexistence of eras in greater depth, the city centre and museum tour is an essential starting point.

The major milestones of Madrid’s transformation
If there is one thing that defines the capital in this century, it is its ability to reinvent itself. A good architectural route must necessarily stop at the projects that have changed the city’s scale and the way it is lived.

The renaturalisation of the Manzanares: the Madrid Río project, led by Burgos & Garrido, Porras La Casta, Rubio & Álvarez-Sala, and West 8, is one of the world’s most successful examples of how to heal an urban scar and return the river to the city’s residents. Our clients from the University of Belgium described it as one of the most highly valued activities of their study visit, to the point of repeating it year after year.

The new skyline: the impact of the area containing the tallest skyscrapers in the European Union has redefined the city’s profile, attracting firms such as Norman Foster, César Pelli, and Pei Cobb Freed & Partners. It is an urban landscape that can be fully understood from Matadero Madrid, the former municipal slaughterhouse transformed into one of the city’s most active cultural centres.

The reinvention of industrial heritage: Madrid has known how to give a second life to its former production and supply spaces. The industrial and collective spaces tour explores these transformations, from warehouses converted into creative centres to markets that have become references in design and gastronomy, also explored in the markets, architecture, and gastronomy tour.

An arsenal of hidden surprises
Beyond the major media-covered projects, Madrid’s true richness lies in its secrets. The city contains a small arsenal of surprises waiting to be discovered: dozens of churches that are true studies in the use of light, fascinating and little-known museums, and a vast network of interconnected green spaces that can be explored through the landscape, nature, and city tour.

In addition, the city is a living catalogue of collective housing, where it is possible to study everything from post-war social experiments to the most innovative private developments, all within the social and private collective housing tour.

The international perspective
The capital has become a magnet for global talent. A specialised itinerary allows us to analyse in situ the interventions of some of the world’s most acclaimed international studios. From Jean Nouvel’s extension of the Reina Sofía Museum, to Herzog & de Meuron’s CaixaForum Madrid, which transformed a former power station into a first-class cultural space, and Dominique Perrault’s Caja Mágica. As an architecture studio from Munich told us after taking a route with us:

“The surprise of entering the Reina Sofía was very positive. I think that only seeing it from the outside would not have allowed us to appreciate Jean Nouvel’s intervention. […] The whole group was very satisfied with the visit… although, in the end, the four hours felt insufficient.”

— Architecture studio, Munich, Germany

Madrid in autumn 2026: the perfect time to visit
If there is one time of year when Madrid becomes the world capital of architecture, it is autumn 2026. Within just a few months, the city brings together a calendar of events that turns any visit into a first-class experience for professionals and design enthusiasts.

In early October, COAM, the Official Association of Architects of Madrid, organises the 23rd International Architecture Week, with around 300 free activities: guided visits to buildings that are usually closed to the public, exhibitions, and conferences that turn the entire city into an open classroom.

From 6 to 8 November, Open House Madrid opens the doors of hundreds of unique buildings that remain inaccessible during the rest of the year, offering a unique opportunity to enter works that are usually only known from the street.

And from 10 to 13 November, IFEMA MADRID hosts the International Construction Week, the largest professional event for the sector in Spain.

Combining any of these events with one of our tailor-made tours is the most complete way to make the most of an architecture trip to Madrid.

Design your own route
Madrid’s architectural, artistic, and landscape offering is impossible to cover in a single visit. That is why, at Artchitectours, we have created a menu of thematic routes to discover the city and let yourself be surprised by it. All our architecture tours in Madrid are tailor-made, designed specifically for professionals, students, and design lovers who are not satisfied with the surface.

Madrid is a city that leaves no one indifferent. Are you ready to discover its true scale?""",
        "https://www.artchitectours.com/madrid-architecture-tour-urban-transformation/",
    ),
]

EVENT_CATEGORIES = [
    (
        "ARCHITECTURE CONGRESS",
        """We are an events agency formed by architects, specialized in construction, architecture, urbanism and design.

Trust in us and in our architects team to design, support, promote, quote, prepare and make possible your recurring architecture congress or conference for your company’s members, association, organism, work mates,…

Discuss the previously fixed issues to the best price, in the best location, with the best logistic team possible and in harmony with the architecture events agency focused in your profile, it is possible with an alliance with us.

From medium and small studios until big international associations have trusted in Artchitectours for their annual congresses organization in Nantes, London, Barcelona, Seville, San Petersburg, Moscow, etc., with guaranteed success.

Ask for references and we will send them to you. We wait your proposals!""",
        "https://www.artchitectours.com/wp-content/uploads/2018/03/architecture-congress-001-320x202.jpg,https://www.artchitectours.com/wp-content/uploads/2018/03/architecture-congress-002-320x202.jpg,https://www.artchitectours.com/wp-content/uploads/2018/03/architecture-congress-003-320x202.jpg",
    ),
    (
        "Conventions",
        """Group Meetings abroad or in the same residence city

As an event related with construction, architecture or design and convened punctually to fix programs, choose candidates or solve other issues; the Conventions must have a high satisfaction degree talking about location, menus, speakers, optional activities, gifts, raffles and afterworks.

That is the reason why working with Artchitectours in finding the best services facilitates your work as we speak the same language. Meeting rooms, spaces for briefings, coffee break, transportation, stewardess. Contact with speakers, hotel, transfers, tours, workshops,…

If your company, association or organization of the construction sector needs to organize a convention, contact us and you will get surprised by our good relationship between quality and price, higher than the competence’s.

We want to organize your Convention!""",
        "https://www.artchitectours.com/wp-content/uploads/2018/03/conventions-001-320x202.jpg,https://www.artchitectours.com/wp-content/uploads/2018/03/conventions-002-320x202.jpg,https://www.artchitectours.com/wp-content/uploads/2018/03/conventions-003-320x202.jpg",
    ),
    (
        "Fairs",
        """Complementary services for Fairs of the Construction, Arquitecture and design scetor.

We support the organization of construction, design and architecture fairs with additional and complementary services to your sale stands and buyers.

We have introduced complementary services in some fairs of the sector, like Feria Construmat, Piscina and Wellness, Smart City Expo… Between them we can find:

Guided visits in the event host city, mobilize the exhibitors in the city, making their knowledge in architecture, urbanism and design of the city grow. It provides a high added value with exclusive visits with presentations done by experts in infrastructures and buildings with forbidden access.

Guided Itineraries inside the Fair are a win win formula in which the visitor has easy access to information, making the visitor reach all the corners of the fair. The visitor has also got distinguished access to key expositors depending on the tour’s subject, they have access to special offers and discounts. On the other side the expositor assures the visit of potential groups of buyers to their stand, and also to stand out the rivals.

Organization of competitions related with the Fair. Competitions for students or for professionals from the creation, design, documents and materials, promotion, follow- up, present the awards,…

Event’s promotion supporting with the design, the social network, sending Newsletters, …

After work events. It is about forming group and creating synergies for after the Fair, wine tasting, musical dinners, TED talks, group Runnings, etc. Any exhibitor travelling will like to participate in the group activities to discover the city and its residents.""",
        "https://www.artchitectours.com/wp-content/uploads/2018/03/architecture-fairs-001-320x202.jpg,https://www.artchitectours.com/wp-content/uploads/2018/03/architecture-fairs-002-320x202.jpg,https://www.artchitectours.com/wp-content/uploads/2018/03/architecture-fairs-004-320x202.jpg",
    ),
    (
        "Seminars",
        """Bring out the best of your Company Seminar or teaching organism, even if it is your objective, the research and learning, professional actualization or a space to reflect.

By working together teachers and disciples, the last ones get trained in research or in the practice of any discipline.

In Artchitectours we help you with your Seminar’s organization, taking part of your company’s responsibility away. Our experience in events, conventions and architecture seminars will help your company to reach the suitable interaction between specialists and participants, favoring a stroonger deepening in the desired field.

Our contact with specialists from the architectonic, urbanistic and design sector as well as our experience working together can be a good contribution in case of need of a specialist to develop the seminar.""",
        "https://www.artchitectours.com/wp-content/uploads/2018/03/architecture-seminars-001-320x202.jpg,https://www.artchitectours.com/wp-content/uploads/2018/03/architecture-seminars-002-320x202.jpg,https://www.artchitectours.com/wp-content/uploads/2018/03/architecture-seminars-003-320x202.jpg",
    ),
]

EVENT_OFFERS = [
    ("Congress locations", "Venues with a design and architecture point of view, hand-picked for your target audience."),
    ("Design-forward hotels", "Accommodation curated for architects, editors and industry delegations."),
    ("Thematic routes", "Half-day and full-day itineraries built around the event's programme."),
    ("Speakers", "Access to local practising architects, historians and critics."),
    ("Guide-architects", "Bilingual architect-guides briefed on your congress theme."),
    ("Services & catering", "On-site logistics, transfers and design-minded catering partners."),
]

EVENT_PROCESS_STEPS = [
    ("01", "Conceptualisation", "We contact the most suitable professional and share and prepare the syllabus with you."),
    ("02", "Budget", "A transparent budget covering the room, stewardesses, accommodation, transportation and every line item."),
    ("03", "Registers", "We handle attendee registration and the paperwork that comes with it."),
    ("04", "Preparation", "Gala dinners, gifts, receipts and the full logistics of your event, prepared in advance."),
    ("05", "Control", "On-site control throughout the event, so nothing is left to chance."),
]

TOUR_PACKAGES = [
    ("4H", "Half-day essentials", "One neighborhood, one architect, one architectural theme. Perfect for a first taste of the city's design DNA."),
    ("8H", "Full-day deep dive", "Two contrasting districts, lunch stop at a design-forward venue, and a curated selection of contemporary and heritage buildings."),
    ("2D", "Weekend immersion", "A structured two-day route covering the city's canonical modernism and its most relevant contemporary interventions."),
    ("3D", "Long-weekend program", "Three days across the metro area, including studio visits and access to buildings otherwise closed to the public."),
]

COMPANY_STATS = [
    ("Collaborators", "80"),
    ("Cities", "90"),
    ("Countries", "50"),
    ("Persons per year", "20,000"),
    ("Clients", "200"),
]

PAGE_GALLERIES = [
    {
        "page_slug": "tailor-made-tours",
        "image_urls": "https://www.artchitectours.com/wp-content/uploads/2018/03/tailor-made-tours-001-320x202.jpg,https://www.artchitectours.com/wp-content/uploads/2018/03/tailor-made-tours-002-320x202.jpg,https://www.artchitectours.com/wp-content/uploads/2018/03/tailor-made-tours-004-320x202.jpg",
    },
    {
        "page_slug": "tour-packages",
        "image_urls": "https://www.artchitectours.com/wp-content/uploads/2018/03/tour-packages-001-320x202.jpg,https://www.artchitectours.com/wp-content/uploads/2018/03/tour-packages-002-320x202.jpg,https://www.artchitectours.com/wp-content/uploads/2018/03/tour-packages-003-320x202.jpg",
    },
    {
        "page_slug": "architecture-workshops",
        "image_urls": "https://www.artchitectours.com/wp-content/uploads/2018/03/architecture-workshops-006-320x202.jpg,https://www.artchitectours.com/wp-content/uploads/2018/03/architecture-workshops-005-320x202.jpg,https://www.artchitectours.com/wp-content/uploads/2018/03/architecture-workshops-001-320x202.jpg",
    },
    {
        "page_slug": "architecture-talks",
        "image_urls": "https://www.artchitectours.com/wp-content/uploads/2018/03/architecture-talks-001-320x202.jpg,https://www.artchitectours.com/wp-content/uploads/2018/03/architecture-talks-005-320x202.jpg,https://www.artchitectours.com/wp-content/uploads/2018/03/architecture-talks-004-320x202.jpg",
    },
]

# ---------------------------------------------------------------------------
# Seeding Master Execution
# ---------------------------------------------------------------------------

def ensure_postgres_db_exists(db_name: str):
    import psycopg2
    import os
    import re
    from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT
    
    db_url = os.getenv("DATABASE_URL")
    if db_url:
        m = re.match(r"postgresql(?:\+psycopg2)?://([^:]+):([^@]+)@([^:]+):(\d+)/(.+)", db_url)
        if m:
            user = m.group(1)
            password = m.group(2)
            host = m.group(3)
            port = m.group(4)
        else:
            user = os.getenv("POSTGRES_USER", "postgres")
            password = os.getenv("POSTGRES_PASSWORD", "akarsh123")
            host = os.getenv("POSTGRES_HOST", "localhost")
            port = os.getenv("POSTGRES_PORT", "5432")
    else:
        user = os.getenv("POSTGRES_USER", "postgres")
        password = os.getenv("POSTGRES_PASSWORD", "akarsh123")
        host = os.getenv("POSTGRES_HOST", "localhost")
        port = os.getenv("POSTGRES_PORT", "5432")

    try:
        conn = psycopg2.connect(
            dbname="postgres",
            user=user,
            password=password,
            host=host,
            port=port
        )
        conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
        cursor = conn.cursor()
        cursor.execute(f"SELECT 1 FROM pg_catalog.pg_database WHERE datname = '{db_name}';")
        exists = cursor.fetchone()
        if not exists:
            print(f"Database '{db_name}' does not exist. Creating...")
            cursor.execute(f'CREATE DATABASE "{db_name}";')
            print(f"Database '{db_name}' created successfully.")
        else:
            print(f"Database '{db_name}' already exists.")
        cursor.close()
        conn.close()
    except Exception as e:
        print(f"[Warning] Failed to check/create database '{db_name}': {e}")


def run_seeding():
    print("=== Starting Unified Database Seeding ===")

    # Ensure central database exists first
    import os
    db_name = os.getenv("POSTGRES_DB")
    if not db_name:
        db_url = os.getenv("DATABASE_URL")
        if db_url:
            db_name = db_url.split("/")[-1].split("?")[0]
        else:
            db_name = "ATT_DB"
    ensure_postgres_db_exists(db_name)

    db_module = importlib.import_module("backend.database")
    SessionLocal = db_module.SessionLocal

    # 1. Initialize Database Schemas
    print("[1/5] Initializing PostgreSQL Schemas & Base Tables...")
    db_module.init_db()
    
    # Initialize tours_service schema tables
    tours_db = importlib.import_module("backend.tours_service.app.db_config")
    importlib.import_module("backend.tours_service.app.models")
    tours_db.Base.metadata.create_all(bind=tours_db.engine)

    # Initialize we_travel_service schema tables
    wetravel_db = importlib.import_module("backend.we_travel_service.app.db_config")
    importlib.import_module("backend.we_travel_service.app.models")
    wetravel_db.Base.metadata.create_all(bind=wetravel_db.engine)

    # Initialize brevo_services schema tables
    brevo_db = importlib.import_module("backend.brevo_services.app.db_config")
    importlib.import_module("backend.brevo_services.app.models")
    brevo_db.Base.metadata.create_all(bind=brevo_db.engine)

    db = SessionLocal()
    try:
        # -------------------------------------------------------------------
                # -------------------------------------------------------------------
        # 2. Seed WeTravel Service
        # -------------------------------------------------------------------
        print("[2/5] Seeding WeTravel Service Admins, Pipeline Stages & Contacts...")
        wetravel_models = importlib.import_module("backend.we_travel_service.app.models")
        wetravel_sec = importlib.import_module("backend.we_travel_service.app.utils.security")

        admin_users_to_seed = [
            {"email": "admin@hirelexa.com", "full_name": "Admin Hirelexa"},
            {"email": "admin@artchitectourstravel.com", "full_name": "Admin Artchitectours"}
        ]

        for admin_info in admin_users_to_seed:
            email = admin_info["email"]
            name = admin_info["full_name"]
            admin_user = db.query(wetravel_models.User).filter(wetravel_models.User.email == email).first()
            if admin_user:
                admin_user.hashed_password = wetravel_sec.hash_password("Admin@123")
                admin_user.role = wetravel_models.UserRole.ADMIN
                admin_user.is_active = True
                admin_user.full_name = admin_user.full_name or name
            else:
                admin_user = wetravel_models.User(
                    email=email,
                    hashed_password=wetravel_sec.hash_password("Admin@123"),
                    full_name=name,
                    role=wetravel_models.UserRole.ADMIN,
                    is_active=True,
                )
                db.add(admin_user)
        db.commit()

        # Pipeline stages
        if db.query(wetravel_models.PipelineStage).count() == 0:
            stages = [
                wetravel_models.PipelineStage(name="New", color_code="#E0F2FE", order_index=0),
                wetravel_models.PipelineStage(name="Itinerary Shared", color_code="#FFEDD5", order_index=1),
                wetravel_models.PipelineStage(name="Booked", color_code="#DCFCE7", order_index=2),
                wetravel_models.PipelineStage(name="Lost", color_code="#FEE2E2", order_index=3),
            ]
            db.add_all(stages)
            db.commit()

        # Contacts
        if db.query(wetravel_models.Contact).count() == 0:
            contacts = [
                wetravel_models.Contact(first_name="LUIS", last_name="SEGUNDO", email="lsegund01@gmail.com"),
                wetravel_models.Contact(first_name="JOSE LUIS", last_name="SANCHEZ", email="arkisanchez1@gmail.com"),
                wetravel_models.Contact(first_name="Test", last_name="User", email="test@example.com"),
            ]
            db.add_all(contacts)
            db.commit()

        # Seed WeTravel Destinations (so Admin Portal http://localhost:5175/create-destination shows destinations)
        # Delete dependent tables first to avoid ForeignKeyViolation errors
        from sqlalchemy import text
        db.execute(text("TRUNCATE TABLE we_travel.bookings, we_travel.tours, we_travel.trip_packages, we_travel.opportunity_trips, we_travel.trips, we_travel.destinations CASCADE;"))
        db.commit()
        for row in DESTINATIONS:
            wetravel_dest = wetravel_models.Destination(
                slug=row["slug"],
                name=row["name"],
                country=row["country"],
                region=CONTINENT_BY_COUNTRY.get(row["country"], "Europe"),
                description=row["description"],
                cover_image=row["image_url"],
                is_featured=True,
            )
            db.add(wetravel_dest)
        db.commit()

        # Seed Guided Tours into WeTravel Trips (shows in both http://localhost:5175/create-tour AND http://localhost:5174/tours-display)

        tours_seed = [
            {
                "title": "BARCELONA – URBAN GROWTH FROM THE SEA",
                "destination": "Barcelona",
                "description": "Experience the urban growth of Barcelona from a completely unique perspective on this 3-hour architectural boat tour along the city’s coastline. Perfect for architecture enthusiasts, photographers, and anyone who wants to admire the cityscape from the water, this tour offers stunning panoramic views of Barcelona’s skyline and iconic landmarks.\n\nThe tour begins at Port Olímpic, the city’s marina, where your boat will set sail along the Mediterranean Sea. From the water, you’ll gain a new appreciation for the city’s blend of historic and contemporary architecture. As you glide past the waterfront, you’ll see the elegant W Barcelona Hotel, the sail-shaped landmark designed by Ricardo Bofill, shimmering above the sea. Nearby, the sleek Port Olímpic towers highlight Barcelona’s urban transformation for the 1992 Olympic Games.\n\nContinuing along the coastline, the boat passes the sandy beaches of Barceloneta, offering views of charming old fisherman’s houses juxtaposed with modern beachfront developments. You’ll also spot Frank Gehry’s iconic Fish Sculpture, a glittering metallic form that has become a symbol of contemporary Barcelona.\n\nAs the tour moves farther northeast, you enter the area of the Fòrum, a district known for its bold contemporary architecture and large-scale urban projects. From the water, you’ll admire striking landmarks such as the triangular Museu Blau (designed by Herzog & de Meuron), the modern photovoltaic pergola, and the imposing high-rise buildings that define the skyline of the new Diagonal Mar and Fòrum neighborhoods. This area showcases Barcelona’s commitment to sustainable urban development and innovative design.\n\nAs you round the city, Barcelona’s skyline unfolds with highlights like Torre Mapfre, Hotel Arts, and, in the distance, the unmistakable silhouette of the Sagrada Família rising above the rooftops. The combination of sea, sand, and city creates a spectacular frame for appreciating Gaudí’s masterpiece and the city’s harmonious blend of historic and modern architecture.\n\nThroughout the tour, an architect guide shares insights into the architectural history, urban planning, and cultural significance of each landmark, giving you a deeper understanding of Barcelona’s evolving identity.\n\nThis tour will help you appreciate the scale of the city and understand the critical urban-planning transformations Barcelona has experienced from the Roman period until nowadays.\n\nCancellation due to weather: If the captain considers that the weather conditions may affect the safety of the navigation, the activity can be rescheduled for another date depending on the availability of the boat, or a refund can be issued.",
                "cover_image": "https://www.artchitectours.com/wp-content/uploads/2025/11/Barcelona-en-1565-van-Wyngaerde-e1764667960314-800x534.jpg",
                "category": "Private Tour",
                "duration_days": 1,
                "min_pax": 1,
                "max_pax": 12,
                "status": wetravel_models.TripStatus.UPCOMING,
                "slug": "barcelona-urban-growth-from-the-sea",
            },
            {
                "title": "BATTERSEA – LANDSCAPE IN TRANSFORMATION, FROM INDUSTRY TO THE CONTEMPORARY CITY",
                "destination": "London",
                "description": "For decades, Battersea was an area of industrial character, with margins and warehouses, strongly marked by the presence of the Battersea Power Station, a power station that supplied a large part of the city of London, consolidated as the “Cathedral of electricity”. Today, this territory has become one of the most emblematic scenarios of the process of contemporary urban transformation of the city.\n\nThis tour proposes to observe the evolution of the Battersea area, the urban and architectural transformations that have made sustainable and mixed-use urban rehabilitation possible on the south bank of the River Thames.\n\nThe starting point is the monumental Battersea Power Station building, one of the most powerful examples of the reuse of industrial heritage in Europe. We will begin by identifying the guidelines of the Master Plan designed by Rafael Viñoly Architects, which gave rise to interventions by studios such as Wilkinson Eyre, Foster + Partners, Gehry Partners and BIG, among others, for the creation of complexes of residences, offices, shops and public spaces.\n\nThe internationally renowned studio Foster + Partners has carried out several interventions in this area, which we will visit throughout the tour: the Battersea Roof Gardens and the 50 Electric Boulevard, an office building that acts as a gateway to the power station from the tube station. On the other side of Battersea Park, we will also find Albion Riverside, a mixed-use building that houses the offices of the studio itself.\n\nThe tour includes works such as the United States Embassy, designed by Kieran Timberlake, a building that shows how even the most hermetic institutions are crossed by contemporary discourses on sustainability and landscape design.\n\nWe will follow the tour of the campus of the Royal College of Art, designed by Herzog & de Meuron. The new volumes are integrated into the university complex, which has existing constructions with sawtooth-shaped roofs, the work of Haworth Tompkins.\n\nAfter a drive south of the Battersea area, we will arrive at the Battersea Arts Centre, a rehabilitation project of the old local council building, reconfigured by the Haworth Tompkins studio.\n\nThis tour invites you to discover how Battersea has managed to transform its industrial past into a vibrant contemporary urban landscape, combining historical memory with architectural innovation. Our tours are focused on architecture and urbanism, perfect for architecture lovers, experts and professionals but also for groups and student trips. Enjoy guided tours around the world with Artchitectours, made by professional architects-guides who will accompany us throughout the itinerary.",
                "cover_image": "https://www.artchitectours.com/wp-content/uploads/2025/06/battersea-industria-contemporanea-2-1-1200x800.jpg",
                "category": "Shared Group",
                "duration_days": 2,
                "min_pax": 2,
                "max_pax": 15,
                "status": wetravel_models.TripStatus.UPCOMING,
                "slug": "battersea-landscape-in-transformation",
            },
            {
                "title": "MILAN – PORTA NUOVA: URBAN REGENERATION AND VERTICAL LANDSCAPE",
                "destination": "Milan",
                "description": "This itinerary focuses on Porta Nuova, the most significant urban regeneration project in recent decades in Milan. This new district redefines the relationship between architecture, public space and sustainability.\n\nWe will start the tour in the area of the Biblioteca degli Alberi public park, a contemporary park that articulates new buildings with the pre-existing urban structure, integrating social, ecological and recreational uses. Here we will explore projects such as Stefano Boeri’s Bosco Verticale – two residential towers covered by more than 900 trees and 20,000 plants – which marked a new model of coexistence between nature and the vertical city, as well as other works such as the House of Memory by baukuh arquitectos.\n\nThen we will head towards Piazza Gae Aulenti, designed by César Pelli, an elevated and circular space that has become a symbol of contemporary Milan. The square is surrounded by the Unicredit Tower, with its characteristic curved façade. Nearby are the first high-end residential skyscrapers, two towers designed by Arquitectonica: the Solaria Tower and the Aria Tower.\n\nNearby, we will visit the Fondazione Giangiacomo Feltrinelli, designed by Herzog & de Meuron, a prismatic volume of glass and concrete that combines cultural, work and public service spaces. The project proposes an elongated architecture with a roof that merges with the façades.\n\nWe will also visit iconic buildings such as the Pirelli Tower by Pier Luigi Nervi, representative of post-war architecture, considered to be the most important of his work. Facing the tower we will see the Hotel Duca d’Aosta on Piazza Duca d’Aosta, designed by Onsitestudio, which speaks to us of a sober design in line with its surroundings.\n\nThis tour shows how Milan has become a laboratory of contemporary architecture and European urbanism, betting on a green and integrated city model. Our tours are perfect for architecture lovers, experts and professionals but also for groups and student trips. Enjoy guided tours around the world with Artchitectours, made by professional architects-guides who will accompany us throughout the itinerary.",
                "cover_image": "https://www.artchitectours.com/wp-content/uploads/2025/07/1-Piazza-Gae-Aulenti-Cesar-Pelli-Milan-Architecture-1200x800.jpg",
                "category": "Architectural Talk",
                "duration_days": 1,
                "min_pax": 1,
                "max_pax": 20,
                "status": wetravel_models.TripStatus.UPCOMING,
                "slug": "milan-porta-nuova-urban-regeneration",
            },
            {
                "title": "NEW YORK – HIGH LINE & WEST VILLAGE",
                "destination": "New York",
                "description": "In this guided tour by an architect, you will see some of the most interesting projects of the City of New York, focusing on the High Line and the West Village. The so-called High Line (James Corner / Field Operations, Diller Scofidio & Renfro) is a large urban park built above an old railway line. The raised platform stopped being used in 1980, almost four decades later, people began to think of other uses reactivate. It has more than 2 kilometers long and it is divided into three sections, which can be accessed by different access points along its route over the city.\n\nDuring the guided tour you will see also the Jim Kempner Gallery (Smith & Thompson), HL 23 (Neil Denari), the High Line 519 building (Lindy Roy) or the London Terrace (Farrar & Watmaugh). In addition, we will visit the historical and theological seminary housing blocks by Cary Tamarkin & Thomas O’Hara, Annabelle Selldorf or the Metal Shutter Houses by Shigeru Ban.\n\nWe will visit the IAC by Frank Gehry or the homes of 100 11th Ave by Jean Nouvel and De Della Valle Bernheimer. We will walk by the Chelsea Modern (Audrey Matlock) and of course for the High Line Building by Morris Adjmi or the DVF Studios by WORK Architecture Co. The Standard Hotel by Todd Schliemann, Polshek Partnership or the High Line Administration Building by Piano and Blinder Belle will be also on our tour, like the Whitney Museum (Piano + Robertson). We will also see buildings by Flank Architecture, Daniel Goldner, Asymptote and Christoff: Finio Architecture or the Palazzo Chupi by artist Julian Schnabel. To conclude, we will observe several homes by Richard Meier including its Westbeth Artists Housing.",
                "cover_image": "https://www.artchitectours.com/wp-content/uploads/2018/11/high-line-new-york-003-1200x800.jpg",
                "category": "Educational Workshop",
                "duration_days": 3,
                "min_pax": 4,
                "max_pax": 25,
                "status": wetravel_models.TripStatus.UPCOMING,
                "slug": "new-york-high-line-west-village",
            },
            {
                "title": "OSLO – URBAN TRANSFORMATION BY THE FJORD: BJØRVIKA AND SØRENGA",
                "destination": "Oslo",
                "description": "This architectural tour invites you to explore the Bjørvika area, a former railway and port freight zone that has been completely redeveloped since the 2000s as part of the “Fjord City” plan, aimed at reorienting the city of Oslo towards its waterfront. To understand the most recent urban transformations, we will focus on the districts of Bjørvika Barcode and Sørenga.\n\nWe begin the tour in the Bjørvika Barcode area, a set of office, residential, and commercial buildings of varying heights, arranged to evoke the barcode pattern that gives the district its name. The master plan was developed by DARK Arkitekter, A-Lab, and MVRDV, who also designed some of the buildings alongside other renowned firms such as Snøhetta and Lund+Slaatto. Highlights include the DNB Building (DARK Arkitekter), with its stepped silhouette and green terraces; the Barcode B.10.1 Building (Snøhetta); the Mid DNB House (MVRDV); and the East DNB House (A-Lab), featuring a large terrace seemingly carved out of the building’s volume.\n\nThe tour continues to Sørenga, an artificial peninsula extending from Bjørvika, transformed into a high-quality residential area offering privileged views of the fjord. Here, urban design seeks to balance density and quality of life, with mid-rise buildings arranged around inner courtyards and connected by waterfront promenades. The urban plan was developed by LPO Arkitekter, and the neighborhood includes housing blocks designed by several architectural firms such as MAD Arkitekter, JVA, and LPO Arkitekter, among others.\n\nOne of Sørenga’s main attractions is its coastal park and public bathing area, Sørenga Sjøbad, designed by LPO Arkitekter — a pier with natural pools that has become a major gathering spot for locals and visitors alike, reinforcing the role of public space as the backbone of the new waterfront. We will end the tour here, enjoying both the public space and panoramic views over the fjord and the city.\n\nThis tour offers a critical insight into how Oslo has redefined its relationship with the fjord through ambitious, sustainable, and architecturally innovative urban regeneration strategies. Perfect for students, professionals, and architecture enthusiasts interested in the contemporary city.\nEnjoy guided tours around the world with Artchitectours, led by professional architect-guides who will accompany you throughout the itinerary.",
                "cover_image": "https://www.artchitectours.com/wp-content/uploads/2025/11/1-Bjorvika-Barcode-Oslo-Architecture-Skyline-1200x800.jpg",
                "category": "Private Tour",
                "duration_days": 1,
                "min_pax": 2,
                "max_pax": 10,
                "status": wetravel_models.TripStatus.UPCOMING,
                "slug": "oslo-urban-transformation-fjord-bjorvika-sorenga",
            },
            {
                "title": "PARIS: RIVE GAUCHE (LEFT BANK)",
                "destination": "Paris",
                "description": "One of the most ambitious projects of twenty first century Paris is the renewal of the industrial area around the rail shaft and Austerlitz Station, to transform it into a new urban space which combines key residential and entertainment areas. In this itinerary we propose a tour of one of the developed areas in this project called Paris Left Bank, beginning it with a visit to one of the most spectacular buildings of the presidency of François Mitterrand, the National Library.\n\nWe will continue through the neighborhood and its new residential buildings to the French Cinematheque by Gehry Partners and Dominique Brard. We will see the new gangways over the Seine by the Feichtinger Architectes, the Palai Omnisports by Andrault-Parrat, and the School of Architecture of the renowned architect, Frédéric Borel.\n\nFollowing the course of the Seine, we will see the building of the Ministry of Economy by Paul Chemetov and Borja Huidobro and the recent renewal of the Batellerieby J.B. Lacoudre. We will finish the tour in the City of Fashion and Design.\n\nEnjoy this amazing tour in Paris and discover the area of the Rive Gauche with one of our guide-architects. Our local experts will organize the best itinerary to suit your interests.",
                "cover_image": "https://www.artchitectours.com/wp-content/uploads/2018/11/paris-left-bank-03-1200x800.jpg",
                "category": "Shared Group",
                "duration_days": 2,
                "min_pax": 1,
                "max_pax": 16,
                "status": wetravel_models.TripStatus.UPCOMING,
                "slug": "paris-rive-gauche-left-bank",
            },
        ]

        for t_data in tours_seed:
            trip_obj = wetravel_models.Trip(**t_data)
            db.add(trip_obj)
        db.commit()

        # -------------------------------------------------------------------
        # 4. Seed Tours Service
        # -------------------------------------------------------------------
        print("[3/5] Seeding Tours Service (Destinations, News, Reviews, Blog)...")
        tours_models = importlib.import_module("backend.tours_service.app.models")

        # Clear existing Tours Service records for a fresh seed
        for m in [
            tours_models.Inquiry,
            tours_models.CompanyStat,
            tours_models.EventProcessStep,
            tours_models.EventOffer,
            tours_models.EventCategory,
            tours_models.NewsArticle,
            tours_models.BlogPost,
            tours_models.Testimonial,
            tours_models.Review,
            tours_models.TourPackage,
            tours_models.Destination,
            tours_models.Country,
            tours_models.Continent,
            tours_models.PageGallery,
        ]:
            db.query(m).delete()
        db.commit()

        # Continents & Countries
        countries_used = sorted({d["country"] for d in DESTINATIONS})
        continent_names = sorted({CONTINENT_BY_COUNTRY[c] for c in countries_used})

        continents = {name: tours_models.Continent(name=name) for name in continent_names}
        db.add_all(continents.values())
        db.flush()

        countries = {
            name: tours_models.Country(name=name, continent=continents[CONTINENT_BY_COUNTRY[name]])
            for name in countries_used
        }
        db.add_all(countries.values())
        db.flush()

        # Destinations
        for row in DESTINATIONS:
            dest = tours_models.Destination(
                slug=row["slug"],
                name=row["name"],
                country=countries[row["country"]],
                image_url=row["image_url"],
                description=row["description"],
                source_url=row["source_url"],
            )
            db.add(dest)
        db.flush()

        # Tour Packages
        for i, (code, title, body) in enumerate(TOUR_PACKAGES):
            db.add(tours_models.TourPackage(duration_code=code, title=title, body=body, sort_order=i))

        # Reviews
        for ctx, loc, author, body in REVIEWS:
            db.add(tours_models.Review(context_type=ctx, context_location=loc, author_name=author, body=body))

        # Testimonials
        for i, (tag, quote, author) in enumerate(TESTIMONIALS):
            db.add(tours_models.Testimonial(tag=tag, quote=quote, author_name=author, sort_order=i))

        # Blog Posts
        base_date = datetime.datetime.now(datetime.timezone.utc)
        for i, (title, image_url, tag, url) in enumerate(BLOG_POSTS):
            db.add(
                tours_models.BlogPost(
                    title=title,
                    image_url=image_url,
                    tag=tag,
                    url=url,
                    published_at=base_date - datetime.timedelta(days=i * 10),
                )
            )

        # Tour News
        for i, (image_url, title, body, url) in enumerate(TOUR_NEWS):
            db.add(
                tours_models.NewsArticle(
                    image_url=image_url,
                    title=title,
                    body=body,
                    url=url,
                    published_at=base_date - datetime.timedelta(days=i * 7),
                )
            )

        # Events Info
        for i, (title, body, image_urls) in enumerate(EVENT_CATEGORIES):
            db.add(tours_models.EventCategory(title=title, body=body, sort_order=i, image_urls=image_urls))

        for i, (title, body) in enumerate(EVENT_OFFERS):
            db.add(tours_models.EventOffer(title=title, body=body, sort_order=i))

        for i, (step, title, body) in enumerate(EVENT_PROCESS_STEPS):
            db.add(tours_models.EventProcessStep(step_number=step, title=title, body=body, sort_order=i))

        # Company Stats
        for i, (label, value) in enumerate(COMPANY_STATS):
            db.add(tours_models.CompanyStat(label=label, value=value, sort_order=i))

        # Page Galleries
        for row in PAGE_GALLERIES:
            db.add(
                tours_models.PageGallery(
                    page_slug=row["page_slug"],
                    image_urls=row["image_urls"],
                )
            )

        db.commit()

        # -------------------------------------------------------------------
        # 4. Seed Brevo Service
        # -------------------------------------------------------------------
        print("[4/5] Seeding Brevo Service (Folders, Lists, Campaigns)...")
        try:
            brevo_seed = importlib.import_module("backend.brevo_services.seed")
            brevo_seed.seed_db()
        except Exception as e:
            print("[ERROR] Failed to seed brevo_services:", e)

        # -------------------------------------------------------------------
        # 5. Seed WeTravel Extra Admins
        # -------------------------------------------------------------------
        print("[5/5] Seeding WeTravel Service Additional Admins...")
        try:
            wetravel_seed = importlib.import_module("backend.we_travel_service.seed")
            wetravel_seed.seed_db()
        except Exception as e:
            print("[ERROR] Failed to seed we_travel_service:", e)

        print("=== Database Seeding Completed Successfully! ===")

    except Exception as e:
        db.rollback()
        print("[ERROR] Error during seeding:", e)
        raise
    finally:
        db.close()

if __name__ == "__main__":
    run_seeding()
