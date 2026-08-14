import os

src_dir = r"C:\Users\91850\OneDrive\Documents\Desktop\hirelexa\A-T-T\src\pages"
original_path = os.path.join(src_dir, "ItinerariesPage.jsx")
library_path = os.path.join(src_dir, "LibraryPage.jsx")

if os.path.exists(original_path):
    with open(original_path, "r", encoding="utf-8") as f:
        original_code = f.read()
    
    # Let's create LibraryPage.jsx by editing original_code
    # 1. Change component name export default function ItinerariesPage -> export default function LibraryPage
    library_code = original_code.replace(
        "export default function ItinerariesPage({ embed = false, embeddedTab = null })",
        "export default function LibraryPage({ embed = false, embeddedTab = null })"
    )
    
    # 2. Modify default category state to 'library'
    library_code = library_code.replace(
        'const [activeCategory, setActiveCategory] = useState("itineraries")',
        'const [activeCategory, setActiveCategory] = useState("library")'
    )
    
    # 3. Update useEffect category switching logic in LibraryPage.jsx
    old_use_effect_cats = """  useEffect(() => {
    if (embed) {
      if (embeddedTab) {
        setActiveCategory(embeddedTab)
      }
    } else if (tab) {
      if (["library", "itineraries", "archived"].includes(tab)) {
        setActiveCategory(tab)
      }
    } else {
      const path = window.location.pathname
      if (path.startsWith("/library")) {
        setActiveCategory("library")
      } else if (path.startsWith("/itineraries")) {
        setActiveCategory("itineraries")
      } else if (path.startsWith("/archived-itineraries")) {
        setActiveCategory("archived")
      }
    }
  }, [embed, embeddedTab, tab])"""

    new_use_effect_library = """  useEffect(() => {
    if (embed) {
      if (embeddedTab) {
        setActiveCategory(embeddedTab)
      }
    } else if (tab) {
      if (tab === "library") {
        setActiveCategory("library")
      } else {
        // Redirect to ItinerariesPage for other tabs
        navigate(`/library/${tab}`)
      }
    } else {
      const path = window.location.pathname
      if (path.includes("/editor/library")) {
        setActiveCategory("library")
      } else {
        setActiveCategory("library")
      }
    }
  }, [embed, embeddedTab, tab, navigate])"""

    library_code = library_code.replace(old_use_effect_cats, new_use_effect_library)
    
    # 4. Write LibraryPage.jsx
    with open(library_path, "w", encoding="utf-8") as f:
        f.write(library_code)
    print("LibraryPage.jsx written successfully!")
    
    # Now let's create the updated ItinerariesPage.jsx
    # 1. Default category state remains "itineraries"
    # 2. Update useEffect category switching logic in ItinerariesPage.jsx to redirect to library page if tab is library
    new_use_effect_itineraries = """  useEffect(() => {
    if (embed) {
      if (embeddedTab) {
        setActiveCategory(embeddedTab)
      }
    } else if (tab) {
      if (tab === "library") {
        navigate("/library/library")
      } else if (["itineraries", "archived"].includes(tab)) {
        setActiveCategory(tab)
      }
    } else {
      const path = window.location.pathname
      if (path.startsWith("/library/library") || path.includes("/editor/library")) {
        navigate("/library/library")
      } else if (path.startsWith("/library/archived") || path.startsWith("/archived-itineraries")) {
        setActiveCategory("archived")
      } else {
        setActiveCategory("itineraries")
      }
    }
  }, [embed, embeddedTab, tab, navigate])"""

    itineraries_code = original_code.replace(old_use_effect_cats, new_use_effect_itineraries)
    
    # Save the updated ItinerariesPage.jsx
    with open(original_path, "w", encoding="utf-8") as f:
        f.write(itineraries_code)
    print("ItinerariesPage.jsx updated successfully!")
    
else:
    print("ItinerariesPage.jsx not found")
