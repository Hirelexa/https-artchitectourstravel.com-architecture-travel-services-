-- Optional one-off cleanup (run AFTER deploying the normalize_cms_lang fix).
--
-- Before the fix, the trips website sent 2-letter language codes ("en"/"es"/"fr")
-- which the backend stored/queried verbatim, creating junk translation rows
-- ("EN"/"ES"/"FR") alongside the canonical admin-edited rows ("ENG"/"ESP"/"FRA").
-- After the fix nothing reads or writes the 2-letter rows, so they can be dropped.
-- This only deletes a 2-letter row when its 3-letter canonical row already exists
-- for the same section/item, so no content is lost. Where only a 2-letter row
-- exists, the read path regenerates the 3-letter row from English on next fetch.

BEGIN;

DELETE FROM we_travel.cms_section_translations t
USING we_travel.cms_section_translations c
WHERE c.section_id = t.section_id
  AND t.language IN ('EN','ES','FR','PT','CA','DE','IT')
  AND c.language = CASE t.language
        WHEN 'EN' THEN 'ENG' WHEN 'ES' THEN 'ESP' WHEN 'FR' THEN 'FRA'
        WHEN 'PT' THEN 'PORT' WHEN 'CA' THEN 'CAT' WHEN 'DE' THEN 'DEU' WHEN 'IT' THEN 'ITA'
      END;

DELETE FROM we_travel.cms_section_item_translations t
USING we_travel.cms_section_item_translations c
WHERE c.item_id = t.item_id
  AND t.language IN ('EN','ES','FR','PT','CA','DE','IT')
  AND c.language = CASE t.language
        WHEN 'EN' THEN 'ENG' WHEN 'ES' THEN 'ESP' WHEN 'FR' THEN 'FRA'
        WHEN 'PT' THEN 'PORT' WHEN 'CA' THEN 'CAT' WHEN 'DE' THEN 'DEU' WHEN 'IT' THEN 'ITA'
      END;

COMMIT;
