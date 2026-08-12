import sys
import os
import json

sys.path.append(r"C:\Users\91850\OneDrive\Documents\Desktop\hirelexa\ATAT_backend\backend\we_travel_service")

# Configure stdout to use utf-8 to prevent console errors
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

from app.db_config import SessionLocal
from app import models

db = SessionLocal()

FORMS_SEED_DATA = {
    "contact": {
        "model": models.FormContactField,
        "trans_model": models.FormContactFieldTranslation,
        "fields": [
            {
                "name": "firstName",
                "label": "First name",
                "field_type": "text",
                "required": True,
                "translations": {
                    "ESP": {"label": "Nombre"},
                    "FRA": {"label": "Prénom"}
                }
            },
            {
                "name": "lastName",
                "label": "Last name",
                "field_type": "text",
                "required": True,
                "translations": {
                    "ESP": {"label": "Apellido"},
                    "FRA": {"label": "Nom de famille"}
                }
            },
            {
                "name": "email",
                "label": "Email",
                "field_type": "email",
                "required": True,
                "translations": {
                    "ESP": {"label": "Correo electrónico"},
                    "FRA": {"label": "E-mail"}
                }
            },
            {
                "name": "phone",
                "label": "Phone",
                "field_type": "tel",
                "required": False,
                "translations": {
                    "ESP": {"label": "Teléfono"},
                    "FRA": {"label": "Téléphone"}
                }
            },
            {
                "name": "destination",
                "label": "Destination",
                "field_type": "text",
                "required": False,
                "translations": {
                    "ESP": {"label": "Destino"},
                    "FRA": {"label": "Destination"}
                }
            },
            {
                "name": "groupSize",
                "label": "Group size",
                "field_type": "number",
                "required": False,
                "translations": {
                    "ESP": {"label": "Tamaño del grupo"},
                    "FRA": {"label": "Taille du groupe"}
                }
            },
            {
                "name": "inquiryType",
                "label": "Inquiry type",
                "field_type": "select",
                "required": False,
                "options": ["Tours", "Conferences", "Trips", "Events", "Presentations / Workshops", "Collaboration", "Other"],
                "translations": {
                    "ESP": {
                        "label": "Tipo de consulta",
                        "options": ["Circuitos", "Conferencias", "Viajes", "Eventos", "Presentaciones / Talleres", "Colaboración", "Otros"]
                    },
                    "FRA": {
                        "label": "Type de demande",
                        "options": ["Circuits", "Conférences", "Voyages", "Événements", "Présentations / Ateliers", "Collaboration", "Autre"]
                    }
                }
            },
            {
                "name": "message",
                "label": "Message",
                "field_type": "textarea",
                "required": False,
                "translations": {
                    "ESP": {"label": "Mensaje"},
                    "FRA": {"label": "Message"}
                }
            },
            {
                "name": "language",
                "label": "Language",
                "field_type": "select",
                "required": False,
                "options": ["English", "French", "Spanish", "Portuguese"],
                "translations": {
                    "ESP": {
                        "label": "Idioma",
                        "options": ["Inglés", "Francés", "Español", "Portugués"]
                    },
                    "FRA": {
                        "label": "Langue",
                        "options": ["Anglais", "Français", "Espagnol", "Portugais"]
                    }
                }
            },
            {
                "name": "subscribeNewsletter",
                "label": "Subscribe to newsletter",
                "field_type": "checkbox",
                "required": False,
                "translations": {
                    "ESP": {"label": "Suscribirse al boletín"},
                    "FRA": {"label": "S'abonner à la newsletter"}
                }
            }
        ]
    },
    "newsletter": {
        "model": models.FormNewsletterField,
        "trans_model": models.FormNewsletterFieldTranslation,
        "fields": [
            {
                "name": "firstName",
                "label": "First name",
                "field_type": "text",
                "required": True,
                "translations": {
                    "ESP": {"label": "Nombre"},
                    "FRA": {"label": "Prénom"}
                }
            },
            {
                "name": "lastName",
                "label": "Last name",
                "field_type": "text",
                "required": True,
                "translations": {
                    "ESP": {"label": "Apellido"},
                    "FRA": {"label": "Nom de famille"}
                }
            },
            {
                "name": "email",
                "label": "Email",
                "field_type": "email",
                "required": True,
                "translations": {
                    "ESP": {"label": "Correo electrónico"},
                    "FRA": {"label": "E-mail"}
                }
            },
            {
                "name": "phone",
                "label": "Phone",
                "field_type": "tel",
                "required": False,
                "translations": {
                    "ESP": {"label": "Teléfono"},
                    "FRA": {"label": "Téléphone"}
                }
            },
            {
                "name": "destination",
                "label": "Destination",
                "field_type": "text",
                "required": True,
                "translations": {
                    "ESP": {"label": "Destino"},
                    "FRA": {"label": "Destination"}
                }
            },
            {
                "name": "groupSize",
                "label": "Group size",
                "field_type": "number",
                "required": True,
                "translations": {
                    "ESP": {"label": "Tamaño del grupo"},
                    "FRA": {"label": "Taille du groupe"}
                }
            },
            {
                "name": "inquiryType",
                "label": "Inquiry type",
                "field_type": "select",
                "required": True,
                "options": ["Newsletter Subscription", "Tour Package", "Tailor Made Tour", "Architecture Workshop", "Architecture Talk", "Other"],
                "translations": {
                    "ESP": {
                        "label": "Tipo de consulta",
                        "options": ["Suscripción al boletín", "Paquete de viaje", "Viaje a medida", "Taller de arquitectura", "Charla de arquitectura", "Otros"]
                    },
                    "FRA": {
                        "label": "Type de demande",
                        "options": ["Inscription à la newsletter", "Forfait de voyage", "Voyage sur mesure", "Atelier d'architecture", "Conférence d'architecture", "Autre"]
                    }
                }
            },
            {
                "name": "message",
                "label": "Message",
                "field_type": "textarea",
                "required": False,
                "translations": {
                    "ESP": {"label": "Mensaje"},
                    "FRA": {"label": "Message"}
                }
            },
            {
                "name": "subscribeNewsletter",
                "label": "Subscribe to newsletter",
                "field_type": "select",
                "required": True,
                "options": ["true::Yes, subscribe me", "false::No"],
                "translations": {
                    "ESP": {
                        "label": "Suscribirse al boletín",
                        "options": ["true::Sí, suscríbeme", "false::No"]
                    },
                    "FRA": {
                        "label": "S'abonner à la newsletter",
                        "options": ["true::Oui, m'abonner", "false::Non"]
                    }
                }
            },
            {
                "name": "language",
                "label": "Language",
                "field_type": "select",
                "required": True,
                "options": ["English", "Spanish", "French", "Portuguese"],
                "translations": {
                    "ESP": {
                        "label": "Idioma",
                        "options": ["Inglés", "Español", "Francés", "Portugués"]
                    },
                    "FRA": {
                        "label": "Langue",
                        "options": ["Anglais", "Espagnol", "Français", "Portugais"]
                    }
                }
            }
        ]
    }
}

try:
    print("=== IMPORTING FORMS AND FIELD TRANSLATIONS ===")

    for key, data in FORMS_SEED_DATA.items():
        field_model = data["model"]
        trans_model = data["trans_model"]

        # Ensure base form exists in CmsForm if needed, but we decoupled it to new tables FormContactField/FormNewsletterField
        # 1. Seed base English fields
        for idx, f in enumerate(data["fields"]):
            db_f = db.query(field_model).filter_by(name=f["name"]).first()
            options_json = json.dumps(f["options"]) if "options" in f else None
            if not db_f:
                db_f = field_model(
                    name=f["name"],
                    label=f["label"],
                    field_type=f["field_type"],
                    required=f["required"],
                    options_json=options_json,
                    sort_order=idx
                )
                db.add(db_f)
                db.commit()
                print(f"[{key.upper()}] Created field: {db_f.name}")
            else:
                db_f.label = f["label"]
                db_f.field_type = f["field_type"]
                db_f.required = f["required"]
                db_f.options_json = options_json
                db_f.sort_order = idx
                db.commit()

            # 2. Seed translations (ESP and FRA)
            for lang, trans_vals in f["translations"].items():
                db_trans = db.query(trans_model).filter_by(field_id=db_f.id, language=lang).first()
                trans_opts_json = json.dumps(trans_vals["options"]) if "options" in trans_vals else None
                if not db_trans:
                    db_trans = trans_model(
                        field_id=db_f.id,
                        language=lang,
                        label=trans_vals["label"],
                        options_json=trans_opts_json
                    )
                    db.add(db_trans)
                    print(f"  - [{lang}] Added translation for {db_f.name}: {db_trans.label}")
                else:
                    db_trans.label = trans_vals["label"]
                    db_trans.options_json = trans_opts_json
                db.commit()

    print("\n=== DISPLAYING FORMS ATTRIBUTES FOR EACH LANGUAGE ===")
    
    for key, data in FORMS_SEED_DATA.items():
        field_model = data["model"]
        trans_model = data["trans_model"]
        
        print(f"\n--- FORM: {key.upper()} ---")
        fields = db.query(field_model).order_by(field_model.sort_order).all()
        
        for lang_code in ["ENG", "ESP", "FRA"]:
            print(f"\nLanguage: {lang_code}")
            for f in fields:
                label = f.label
                opts = f.options
                if lang_code != "ENG":
                    trans = db.query(trans_model).filter_by(field_id=f.id, language=lang_code).first()
                    if trans:
                        label = trans.label
                        opts = trans.options
                print(f"  Field: {f.name:<20} | Type: {f.field_type:<8} | Req: {str(f.required):<5} | Label: {label:<25} | Options: {opts}")

    print("\nSUCCESS: Both forms and all translations imported and validated successfully!")

except Exception as e:
    print(f"\nERROR: {e}")
    db.rollback()
    sys.exit(1)
finally:
    db.close()
