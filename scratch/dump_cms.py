import urllib.request, json

slugs = ['home', 'trips', 'club', 'services', 'about', 'contact', 'global-header', 'global-footer']
for s in slugs:
    url = f'http://localhost:8000/we-travel/api/v1/cms/pages/{s}?lang=ENG'
    try:
        data = json.loads(urllib.request.urlopen(url).read().decode('utf-8'))
        print(f'=== PAGE: {s} ===')
        for sec in data.get('sections', []):
            title = (sec['title'] or '')[:30]
            subtitle = (sec['subtitle'] or '')[:30]
            body = (sec['body'] or '')[:30]
            img = (sec['image_url'] or '')[:30]
            media = (sec['media_json'] or '')[:30]
            items = len(sec.get('items', []))
            print(f"  [{sec['section_key']}]: title='{title}' sub='{subtitle}' body='{body}' img='{img}' media='{media}' items={items}")
    except Exception as e:
        print(f'=== PAGE: {s} ERROR: {e} ===')
