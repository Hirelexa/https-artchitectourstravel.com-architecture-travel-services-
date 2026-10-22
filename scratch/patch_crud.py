import re

path = 'C:/Users/HP/Documents/GitHub/https-artchitectourstravel.com-architecture-travel-services-/backend/we_travel_service/app/crud.py'

with open(path, 'r', encoding='utf-8') as f:
    text = f.read()

# Replace section trans fallback
old_sec_pattern = """        trans = db.query(models.CmsSectionTranslation).filter_by(section_id=sec.id, language=lang_code).first()
        if trans:
            title = trans.title
            subtitle = trans.subtitle
            body = trans.body"""

new_sec_pattern = """        trans = db.query(models.CmsSectionTranslation).filter_by(section_id=sec.id, language=lang_code).first()
        if trans:
            title = trans.title if trans.title is not None else sec.title
            subtitle = trans.subtitle if trans.subtitle is not None else sec.subtitle
            body = trans.body if trans.body is not None else sec.body"""

# Replace item trans fallback
old_item_pattern = """            it_trans = db.query(models.CmsSectionItemTranslation).filter_by(item_id=item.id, language=lang_code).first()
            if it_trans:
                item_title = it_trans.title
                item_subtitle = it_trans.subtitle
                item_body = it_trans.body"""

new_item_pattern = """            it_trans = db.query(models.CmsSectionItemTranslation).filter_by(item_id=item.id, language=lang_code).first()
            if it_trans:
                item_title = it_trans.title if it_trans.title is not None else item.title
                item_subtitle = it_trans.subtitle if it_trans.subtitle is not None else item.subtitle
                item_body = it_trans.body if it_trans.body is not None else item.body"""

# Normalize line endings for replacement
text_lf = text.replace('\r\n', '\n')
assert old_sec_pattern in text_lf, "old_sec_pattern not found!"
assert old_item_pattern in text_lf, "old_item_pattern not found!"

text_lf = text_lf.replace(old_sec_pattern, new_sec_pattern)
text_lf = text_lf.replace(old_item_pattern, new_item_pattern)

with open(path, 'w', encoding='utf-8', newline='\r\n') as f:
    f.write(text_lf)

print("crud.py successfully updated with fallbacks!")
