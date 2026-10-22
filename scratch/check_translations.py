import sys
from dotenv import load_dotenv
load_dotenv('C:/Users/HP/Documents/GitHub/https-artchitectourstravel.com-architecture-travel-services-/.env')
sys.path.insert(0, 'C:/Users/HP/Documents/GitHub/https-artchitectourstravel.com-architecture-travel-services-/backend/we_travel_service')
from app.db_config import SessionLocal
from app.models import CmsPage, CmsSection, CmsSectionTranslation, CmsSectionItem, CmsSectionItemTranslation

db = SessionLocal()
home = db.query(CmsPage).filter_by(slug="home").first()
print("Home sections count:", len(home.sections))
for s in home.sections:
    trans_list = db.query(CmsSectionTranslation).filter_by(section_id=s.id).all()
    print(f"Section [{s.section_key}]: (raw sec.title={s.title!r}, sec.image_url={s.image_url!r})")
    for t in trans_list:
        print(f"   lang={t.language}: title={t.title!r}, sub={t.subtitle!r}, body={t.body!r}")
