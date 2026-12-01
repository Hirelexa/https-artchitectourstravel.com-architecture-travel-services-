import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db_config import Base


class Continent(Base):
    __tablename__ = "continents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)

    countries: Mapped[list["Country"]] = relationship(back_populates="continent")


class Country(Base):
    __tablename__ = "countries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(150), unique=True, nullable=False)
    continent_id: Mapped[int] = mapped_column(ForeignKey("continents.id"), nullable=False)

    continent: Mapped["Continent"] = relationship(back_populates="countries")
    destinations: Mapped[list["Destination"]] = relationship(back_populates="country")


class Destination(Base):
    __tablename__ = "destinations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    slug: Mapped[str] = mapped_column(String(150), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    country_id: Mapped[int] = mapped_column(ForeignKey("countries.id"), nullable=False)
    image_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    source_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    is_bookable: Mapped[bool] = mapped_column(default=True, nullable=False)
    vat_rate: Mapped[float] = mapped_column(default=0.0, nullable=False)
    base_price_4h: Mapped[float] = mapped_column(default=350.0, nullable=False)
    base_price_8h: Mapped[float] = mapped_column(default=700.0, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    country: Mapped["Country"] = relationship(back_populates="destinations")


class TourPackage(Base):
    __tablename__ = "tour_packages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    duration_code: Mapped[str] = mapped_column(String(10), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class Review(Base):
    __tablename__ = "reviews"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    context_type: Mapped[str] = mapped_column(String(100), nullable=False)
    context_location: Mapped[str | None] = mapped_column(String(150), nullable=True)
    author_name: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Testimonial(Base):
    __tablename__ = "testimonials"
    __table_args__ = (CheckConstraint("tag IN ('talks', 'workshops', 'events')", name="testimonial_tag_check"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tag: Mapped[str] = mapped_column(String(20), nullable=False)
    quote: Mapped[str] = mapped_column(Text, nullable=False)
    author_name: Mapped[str] = mapped_column(String(200), nullable=False)
    language: Mapped[str] = mapped_column(String(10), nullable=False, default="ENG")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class BlogPost(Base):
    __tablename__ = "blog_posts"
    __table_args__ = (
        CheckConstraint("tag IN ('Essay', 'Journal', 'Guide', 'History')", name="blog_post_tag_check"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    image_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    tag: Mapped[str] = mapped_column(String(20), nullable=False)
    url: Mapped[str] = mapped_column(String(1000), nullable=False)
    published_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class NewsArticle(Base):
    __tablename__ = "news_articles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    image_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    url: Mapped[str] = mapped_column(String(1000), nullable=False)
    published_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class EventCategory(Base):
    __tablename__ = "event_categories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    image_urls: Mapped[str | None] = mapped_column(Text, nullable=True)
    language: Mapped[str] = mapped_column(String(10), nullable=False, default="ENG")


class EventOffer(Base):
    __tablename__ = "event_offers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    language: Mapped[str] = mapped_column(String(10), nullable=False, default="ENG")


class EventProcessStep(Base):
    __tablename__ = "event_process_steps"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    step_number: Mapped[str] = mapped_column(String(10), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    language: Mapped[str] = mapped_column(String(10), nullable=False, default="ENG")


class CompanyStat(Base):
    __tablename__ = "company_stats"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    label: Mapped[str] = mapped_column(String(100), nullable=False)
    value: Mapped[str] = mapped_column(String(50), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class Inquiry(Base):
    __tablename__ = "inquiries"
    __table_args__ = (
        CheckConstraint(
            "form_type IN ('contact', 'tour-package', 'tailor-made', 'talk', 'workshop')",
            name="inquiry_form_type_check",
        ),
        CheckConstraint(
            "status IN ('received', 'in_review', 'responded', 'closed', "
            "'New', 'In Progress', 'Qualified', 'Converted', 'Closed', 'Lost')",
            name="inquiry_status_check",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    form_type: Mapped[str] = mapped_column(String(20), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    city: Mapped[str | None] = mapped_column(String(150), nullable=True)
    date: Mapped[datetime.date | None] = mapped_column(Date, nullable=True)
    package_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    group_size: Mapped[str | None] = mapped_column(String(50), nullable=True)
    duration: Mapped[str | None] = mapped_column(String(50), nullable=True)
    interests: Mapped[str | None] = mapped_column(String(500), nullable=True)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="New")
    source: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # cf261126 contact-data: the visitor's preferred language (was dropped).
    language: Mapped[str | None] = mapped_column(String(30), nullable=True)
    # Admin-added custom form fields that don't map to a fixed column above,
    # so the CMS form builder can add fields without a migration each time.
    extra_fields: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, onupdate=func.now())
    # Soft link to a we_travel.users.id admin/staff member handling this inquiry.
    assigned_user_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Soft link to brevo.contacts.id (cross-service — see the inline upsert in
    # app.py's create_inquiry) so a Contact's detail view can show inquiries from them.
    brevo_contact_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Form fields 01/12: fields every Tours form sends get their own columns
    # (they used to live only in extra_fields JSON).
    phone: Mapped[str | None] = mapped_column(String(60), nullable=True)
    country: Mapped[str | None] = mapped_column(String(120), nullable=True)
    subscribe_newsletter: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    privacy_consent: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    privacy_consent_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PageGallery(Base):
    __tablename__ = "page_galleries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    page_slug: Mapped[str] = mapped_column(String(50), unique=True, index=True, nullable=False)
    image_urls: Mapped[str | None] = mapped_column(Text, nullable=True)

    @property
    def images(self) -> list[str]:
        if not self.image_urls:
            return []
        return [url.strip() for url in self.image_urls.split(",") if url.strip()]


class CmsPage(Base):
    __tablename__ = "cms_pages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    slug: Mapped[str] = mapped_column(String(150), unique=True, index=True, nullable=False)
    title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    is_published: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    sections: Mapped[list["CmsSection"]] = relationship(back_populates="page", order_by="CmsSection.sort_order", cascade="all, delete-orphan")


class CmsSection(Base):
    __tablename__ = "cms_sections"
    __table_args__ = (UniqueConstraint("page_id", "section_key", name="uq_cms_section_page_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    page_id: Mapped[int] = mapped_column(ForeignKey("cms_pages.id"), nullable=False)
    section_key: Mapped[str] = mapped_column(String(100), nullable=False)
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    subtitle: Mapped[str | None] = mapped_column(Text, nullable=True)
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    image_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    media_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    page: Mapped["CmsPage"] = relationship(back_populates="sections")
    items: Mapped[list["CmsSectionItem"]] = relationship(back_populates="section", order_by="CmsSectionItem.sort_order", cascade="all, delete-orphan")
    translations: Mapped[list["CmsSectionTranslation"]] = relationship(back_populates="section", cascade="all, delete-orphan")


# Repeatable child rows under a CmsSection — marquee phrases, logo/partner
# tiles, phone-number entries, footer/social links, discount tiers, etc.
# Generic on purpose so one model covers every "collection" content need
# instead of a bespoke table per content type.
class CmsSectionItem(Base):
    __tablename__ = "cms_section_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    section_id: Mapped[int] = mapped_column(ForeignKey("cms_sections.id"), nullable=False)
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    subtitle: Mapped[str | None] = mapped_column(Text, nullable=True)
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    image_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    link_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    section: Mapped["CmsSection"] = relationship(back_populates="items")
    translations: Mapped[list["CmsSectionItemTranslation"]] = relationship(back_populates="item", cascade="all, delete-orphan")


# ── Dynamic form builder — lets the admin add/edit/delete/reorder fields on
# the Tours site's contact-style forms (contact, tour-package, tailor-made,
# talk, workshop, event) without a code change. ──
class CmsForm(Base):
    __tablename__ = "cms_forms"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    form_key: Mapped[str] = mapped_column(String(50), unique=True, index=True, nullable=False)
    title: Mapped[str | None] = mapped_column(String(200), nullable=True)

    fields: Mapped[list["CmsFormField"]] = relationship(back_populates="form", order_by="CmsFormField.sort_order", cascade="all, delete-orphan")


class CmsFormField(Base):
    __tablename__ = "cms_form_fields"
    __table_args__ = (UniqueConstraint("form_id", "name", name="uq_cms_form_field_form_name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    form_id: Mapped[int] = mapped_column(ForeignKey("cms_forms.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    label: Mapped[str] = mapped_column(String(200), nullable=False)
    field_type: Mapped[str] = mapped_column(String(20), nullable=False, default="text")
    required: Mapped[bool] = mapped_column(default=False)
    options_json: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON-encoded list, for "select"
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    form: Mapped["CmsForm"] = relationship(back_populates="fields")

    @property
    def options(self) -> list[str] | None:
        if not self.options_json:
            return None
        import json
        try:
            return json.loads(self.options_json)
        except (json.JSONDecodeError, TypeError):
            return None


class CmsSectionTranslation(Base):
    __tablename__ = "cms_section_translations"
    __table_args__ = (UniqueConstraint("section_id", "language", name="uq_cms_section_lang"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    section_id: Mapped[int] = mapped_column(ForeignKey("cms_sections.id", ondelete="CASCADE"), nullable=False)
    language: Mapped[str] = mapped_column(String(10), nullable=False)  # ENG, ESP, FRA, PORT, CAT
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    subtitle: Mapped[str | None] = mapped_column(Text, nullable=True)
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    image_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)

    section: Mapped["CmsSection"] = relationship(back_populates="translations")


class CmsSectionItemTranslation(Base):
    __tablename__ = "cms_section_item_translations"
    __table_args__ = (UniqueConstraint("item_id", "language", name="uq_cms_section_item_lang"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("cms_section_items.id", ondelete="CASCADE"), nullable=False)
    language: Mapped[str] = mapped_column(String(10), nullable=False)  # ENG, ESP, FRA, PORT, CAT
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    subtitle: Mapped[str | None] = mapped_column(Text, nullable=True)
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    image_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    link_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)

    item: Mapped["CmsSectionItem"] = relationship(back_populates="translations")


# ---------------------------------------------------------------------------
# Decoupled Forms & Translations Models (Tours Portal)
# ---------------------------------------------------------------------------

# 1. Contact Form
class FormContactField(Base):
    __tablename__ = "form_contact_fields"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, index=True, nullable=False)
    label: Mapped[str] = mapped_column(String(200), nullable=False)
    field_type: Mapped[str] = mapped_column(String(20), nullable=False, default="text")
    required: Mapped[bool] = mapped_column(default=False)
    options_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    translations: Mapped[list["FormContactFieldTranslation"]] = relationship(back_populates="field", cascade="all, delete-orphan")

    @property
    def options(self) -> list[str] | None:
        if not self.options_json:
            return None
        import json
        try:
            return json.loads(self.options_json)
        except (json.JSONDecodeError, TypeError):
            return None

class FormContactFieldTranslation(Base):
    __tablename__ = "form_contact_field_translations"
    __table_args__ = (UniqueConstraint("field_id", "language", name="uq_form_contact_field_trans_lang"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    field_id: Mapped[int] = mapped_column(ForeignKey("form_contact_fields.id", ondelete="CASCADE"), nullable=False)
    language: Mapped[str] = mapped_column(String(10), nullable=False)
    label: Mapped[str] = mapped_column(String(200), nullable=False)
    options_json: Mapped[str | None] = mapped_column(Text, nullable=True)

    field: Mapped["FormContactField"] = relationship(back_populates="translations")

    @property
    def options(self) -> list[str] | None:
        if not self.options_json:
            return None
        import json
        try:
            return json.loads(self.options_json)
        except (json.JSONDecodeError, TypeError):
            return None


# 2. Newsletter Form
class FormNewsletterField(Base):
    __tablename__ = "form_newsletter_fields"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, index=True, nullable=False)
    label: Mapped[str] = mapped_column(String(200), nullable=False)
    field_type: Mapped[str] = mapped_column(String(20), nullable=False, default="text")
    required: Mapped[bool] = mapped_column(default=False)
    options_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    translations: Mapped[list["FormNewsletterFieldTranslation"]] = relationship(back_populates="field", cascade="all, delete-orphan")

    @property
    def options(self) -> list[str] | None:
        if not self.options_json:
            return None
        import json
        try:
            return json.loads(self.options_json)
        except (json.JSONDecodeError, TypeError):
            return None

class FormNewsletterFieldTranslation(Base):
    __tablename__ = "form_newsletter_field_translations"
    __table_args__ = (UniqueConstraint("field_id", "language", name="uq_form_newsletter_field_trans_lang"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    field_id: Mapped[int] = mapped_column(ForeignKey("form_newsletter_fields.id", ondelete="CASCADE"), nullable=False)
    language: Mapped[str] = mapped_column(String(10), nullable=False)
    label: Mapped[str] = mapped_column(String(200), nullable=False)
    options_json: Mapped[str | None] = mapped_column(Text, nullable=True)

    field: Mapped["FormNewsletterField"] = relationship(back_populates="translations")

    @property
    def options(self) -> list[str] | None:
        if not self.options_json:
            return None
        import json
        try:
            return json.loads(self.options_json)
        except (json.JSONDecodeError, TypeError):
            return None


# 3. Tailor Made Tours Form
class FormTailorMadeField(Base):
    __tablename__ = "form_tailor_made_fields"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, index=True, nullable=False)
    label: Mapped[str] = mapped_column(String(200), nullable=False)
    field_type: Mapped[str] = mapped_column(String(20), nullable=False, default="text")
    required: Mapped[bool] = mapped_column(default=False)
    options_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    translations: Mapped[list["FormTailorMadeFieldTranslation"]] = relationship(back_populates="field", cascade="all, delete-orphan")

    @property
    def options(self) -> list[str] | None:
        if not self.options_json:
            return None
        import json
        try:
            return json.loads(self.options_json)
        except (json.JSONDecodeError, TypeError):
            return None

class FormTailorMadeFieldTranslation(Base):
    __tablename__ = "form_tailor_made_field_translations"
    __table_args__ = (UniqueConstraint("field_id", "language", name="uq_form_tailor_made_field_trans_lang"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    field_id: Mapped[int] = mapped_column(ForeignKey("form_tailor_made_fields.id", ondelete="CASCADE"), nullable=False)
    language: Mapped[str] = mapped_column(String(10), nullable=False)
    label: Mapped[str] = mapped_column(String(200), nullable=False)
    options_json: Mapped[str | None] = mapped_column(Text, nullable=True)

    field: Mapped["FormTailorMadeField"] = relationship(back_populates="translations")

    @property
    def options(self) -> list[str] | None:
        if not self.options_json:
            return None
        import json
        try:
            return json.loads(self.options_json)
        except (json.JSONDecodeError, TypeError):
            return None


# 4. Tour Packages Form
class FormTourPackageField(Base):
    __tablename__ = "form_tour_package_fields"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, index=True, nullable=False)
    label: Mapped[str] = mapped_column(String(200), nullable=False)
    field_type: Mapped[str] = mapped_column(String(20), nullable=False, default="text")
    required: Mapped[bool] = mapped_column(default=False)
    options_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    translations: Mapped[list["FormTourPackageFieldTranslation"]] = relationship(back_populates="field", cascade="all, delete-orphan")

    @property
    def options(self) -> list[str] | None:
        if not self.options_json:
            return None
        import json
        try:
            return json.loads(self.options_json)
        except (json.JSONDecodeError, TypeError):
            return None

class FormTourPackageFieldTranslation(Base):
    __tablename__ = "form_tour_package_field_translations"
    __table_args__ = (UniqueConstraint("field_id", "language", name="uq_form_tour_package_field_trans_lang"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    field_id: Mapped[int] = mapped_column(ForeignKey("form_tour_package_fields.id", ondelete="CASCADE"), nullable=False)
    language: Mapped[str] = mapped_column(String(10), nullable=False)
    label: Mapped[str] = mapped_column(String(200), nullable=False)
    options_json: Mapped[str | None] = mapped_column(Text, nullable=True)

    field: Mapped["FormTourPackageField"] = relationship(back_populates="translations")

    @property
    def options(self) -> list[str] | None:
        if not self.options_json:
            return None
        import json
        try:
            return json.loads(self.options_json)
        except (json.JSONDecodeError, TypeError):
            return None


# 5. Workshops Form
class FormWorkshopField(Base):
    __tablename__ = "form_workshop_fields"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, index=True, nullable=False)
    label: Mapped[str] = mapped_column(String(200), nullable=False)
    field_type: Mapped[str] = mapped_column(String(20), nullable=False, default="text")
    required: Mapped[bool] = mapped_column(default=False)
    options_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    translations: Mapped[list["FormWorkshopFieldTranslation"]] = relationship(back_populates="field", cascade="all, delete-orphan")

    @property
    def options(self) -> list[str] | None:
        if not self.options_json:
            return None
        import json
        try:
            return json.loads(self.options_json)
        except (json.JSONDecodeError, TypeError):
            return None

class FormWorkshopFieldTranslation(Base):
    __tablename__ = "form_workshop_field_translations"
    __table_args__ = (UniqueConstraint("field_id", "language", name="uq_form_workshop_field_trans_lang"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    field_id: Mapped[int] = mapped_column(ForeignKey("form_workshop_fields.id", ondelete="CASCADE"), nullable=False)
    language: Mapped[str] = mapped_column(String(10), nullable=False)
    label: Mapped[str] = mapped_column(String(200), nullable=False)
    options_json: Mapped[str | None] = mapped_column(Text, nullable=True)

    field: Mapped["FormWorkshopField"] = relationship(back_populates="translations")

    @property
    def options(self) -> list[str] | None:
        if not self.options_json:
            return None
        import json
        try:
            return json.loads(self.options_json)
        except (json.JSONDecodeError, TypeError):
            return None


# 6. Talks Form
class FormTalkField(Base):
    __tablename__ = "form_talk_fields"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, index=True, nullable=False)
    label: Mapped[str] = mapped_column(String(200), nullable=False)
    field_type: Mapped[str] = mapped_column(String(20), nullable=False, default="text")
    required: Mapped[bool] = mapped_column(default=False)
    options_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    translations: Mapped[list["FormTalkFieldTranslation"]] = relationship(back_populates="field", cascade="all, delete-orphan")

    @property
    def options(self) -> list[str] | None:
        if not self.options_json:
            return None
        import json
        try:
            return json.loads(self.options_json)
        except (json.JSONDecodeError, TypeError):
            return None

class FormTalkFieldTranslation(Base):
    __tablename__ = "form_talk_field_translations"
    __table_args__ = (UniqueConstraint("field_id", "language", name="uq_form_talk_field_trans_lang"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    field_id: Mapped[int] = mapped_column(ForeignKey("form_talk_fields.id", ondelete="CASCADE"), nullable=False)
    language: Mapped[str] = mapped_column(String(10), nullable=False)
    label: Mapped[str] = mapped_column(String(200), nullable=False)
    options_json: Mapped[str | None] = mapped_column(Text, nullable=True)

    field: Mapped["FormTalkField"] = relationship(back_populates="translations")

    @property
    def options(self) -> list[str] | None:
        if not self.options_json:
            return None
        import json
        try:
            return json.loads(self.options_json)
        except (json.JSONDecodeError, TypeError):
            return None
