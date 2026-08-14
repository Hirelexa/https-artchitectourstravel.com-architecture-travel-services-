import requests
import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

api_base = 'https://3-111-170-250.sslip.io/we-travel/api/v1'
login_res = requests.post(f'{api_base}/auth/login', json={'email': 'admin@artchitectourstravel.com', 'password': 'Admin@123'}, verify=False)
token = login_res.json().get('access_token')

headers = {'Authorization': f'Bearer {token}'}
for lang in ['ENG', 'ESP', 'FRA']:
    print(f"=== Language: {lang} ===")
    forms_res = requests.get(f'{api_base}/cms/forms?lang={lang}', headers=headers, verify=False)
    for f in forms_res.json():
        print(f"  Form: {f['title']} ({f['form_key']}) -> {len(f['fields'])} fields")
