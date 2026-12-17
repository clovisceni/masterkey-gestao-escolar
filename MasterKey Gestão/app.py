from flask import Flask, request, redirect, url_for, render_template_string, send_file, flash, send_from_directory, session, g, abort
import sqlite3, os, io, csv, re, secrets, hmac, json, threading, time, socket
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from werkzeug.security import generate_password_hash, check_password_hash

APP_DIR = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(APP_DIR, 'masterkey.db')
BACKUP_DIR = os.path.join(APP_DIR, 'backups')
os.makedirs(BACKUP_DIR, exist_ok=True)
app = Flask(__name__)
SECRET_FILE = os.path.join(APP_DIR, '.masterkey_secret')

def load_secret_key():
    configured=os.environ.get('MASTERKEY_SECRET_KEY')
    if configured:
        return configured
    try:
        with open(SECRET_FILE,'r',encoding='utf-8') as secret_file:
            return secret_file.read().strip()
    except FileNotFoundError:
        key=secrets.token_hex(32)
        try:
            with open(SECRET_FILE,'x',encoding='utf-8') as secret_file:
                secret_file.write(key)
        except FileExistsError:
            with open(SECRET_FILE,'r',encoding='utf-8') as secret_file:
                return secret_file.read().strip()
        return key

app.secret_key = load_secret_key()
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax',
                  SESSION_COOKIE_SECURE=os.environ.get('MASTERKEY_HTTPS_ONLY')=='1',
                  PERMANENT_SESSION_LIFETIME=timedelta(hours=8))
app.config['MAX_CONTENT_LENGTH'] = 100 * 1024 * 1024
PHOTO_DIR = os.path.join(APP_DIR, 'student_photos')
os.makedirs(PHOTO_DIR, exist_ok=True)

MODULES = [('Windows',2),('E-mail',1),('Word',6),('Segurança Digital',1),('PowerPoint',6),('Computação em Nuvem',1),('Inteligência Artificial',2),('Excel',8)]
DEFAULT_COURSE_NAME = 'Informática Descomplicada'

def db():
    c=sqlite3.connect(DB,timeout=20); c.row_factory=sqlite3.Row; c.execute('PRAGMA foreign_keys=ON'); c.execute('PRAGMA busy_timeout=20000'); return c
def init():
    c=db(); c.executescript('''
    CREATE TABLE IF NOT EXISTS courses(id INTEGER PRIMARY KEY, name TEXT NOT NULL COLLATE NOCASE UNIQUE, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS course_subjects(id INTEGER PRIMARY KEY, course_id INTEGER NOT NULL REFERENCES courses(id) ON DELETE CASCADE, name TEXT NOT NULL COLLATE NOCASE, lesson_count INTEGER NOT NULL CHECK(lesson_count>0), position INTEGER NOT NULL DEFAULT 0, UNIQUE(course_id,name));
    CREATE TABLE IF NOT EXISTS teachers(id INTEGER PRIMARY KEY, name TEXT NOT NULL COLLATE NOCASE UNIQUE, phone TEXT NOT NULL DEFAULT '', active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS classes(id INTEGER PRIMARY KEY, name TEXT NOT NULL, schedule TEXT DEFAULT '', teacher TEXT DEFAULT '', course_id INTEGER REFERENCES courses(id));
    CREATE TABLE IF NOT EXISTS students(id INTEGER PRIMARY KEY, name TEXT NOT NULL, phone TEXT DEFAULT '', notes TEXT DEFAULT '');
    CREATE TABLE IF NOT EXISTS enrollments(id INTEGER PRIMARY KEY, student_id INTEGER REFERENCES students(id), class_id INTEGER REFERENCES classes(id), start_date TEXT NOT NULL, entry_module TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'ativa', status_changed_at TEXT DEFAULT '', status_note TEXT DEFAULT '', UNIQUE(student_id,class_id));
    CREATE TABLE IF NOT EXISTS meetings(id INTEGER PRIMARY KEY, class_id INTEGER REFERENCES classes(id), meeting_date TEXT NOT NULL, module TEXT NOT NULL, lesson INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'realizada', status_note TEXT DEFAULT '', created_by INTEGER REFERENCES users(id), updated_by INTEGER REFERENCES users(id), UNIQUE(class_id,meeting_date,module,lesson));
    CREATE TABLE IF NOT EXISTS attendance(meeting_id INTEGER REFERENCES meetings(id) ON DELETE CASCADE, student_id INTEGER REFERENCES students(id), mark TEXT NOT NULL, PRIMARY KEY(meeting_id,student_id));
    CREATE TABLE IF NOT EXISTS module_progress(enrollment_id INTEGER REFERENCES enrollments(id) ON DELETE CASCADE, module TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('Concluído','Pendente')), source TEXT DEFAULT 'initial_import', PRIMARY KEY(enrollment_id,module));
    CREATE TABLE IF NOT EXISTS module_grades(enrollment_id INTEGER NOT NULL REFERENCES enrollments(id) ON DELETE CASCADE, module TEXT NOT NULL, score REAL NOT NULL CHECK(score>=0 AND score<=10), note TEXT DEFAULT '', graded_at TEXT NOT NULL, updated_by INTEGER REFERENCES users(id), updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(enrollment_id,module));
    CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE, full_name TEXT NOT NULL, title TEXT NOT NULL DEFAULT '', password_hash TEXT NOT NULL, must_change_password INTEGER NOT NULL DEFAULT 1, active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS enrollment_status_history(id INTEGER PRIMARY KEY, enrollment_id INTEGER NOT NULL REFERENCES enrollments(id) ON DELETE CASCADE, status TEXT NOT NULL, effective_date TEXT NOT NULL, note TEXT DEFAULT '', changed_by INTEGER REFERENCES users(id), created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS audit_log(id INTEGER PRIMARY KEY, actor_id INTEGER REFERENCES users(id) ON DELETE SET NULL, actor_name TEXT NOT NULL DEFAULT 'Sistema', action TEXT NOT NULL, entity TEXT NOT NULL, entity_id INTEGER, details TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
    ''')
    if 'photo_filename' not in {r['name'] for r in c.execute('PRAGMA table_info(students)') }:
        c.execute("ALTER TABLE students ADD COLUMN photo_filename TEXT DEFAULT ''")
    class_columns={r['name'] for r in c.execute('PRAGMA table_info(classes)')}
    if 'course_id' not in class_columns: c.execute('ALTER TABLE classes ADD COLUMN course_id INTEGER REFERENCES courses(id)')
    enrollment_columns={r['name'] for r in c.execute('PRAGMA table_info(enrollments)')}
    for column,definition in [('status',"TEXT NOT NULL DEFAULT 'ativa'"),('status_changed_at',"TEXT DEFAULT ''"),('status_note',"TEXT DEFAULT ''")]:
        if column not in enrollment_columns: c.execute(f'ALTER TABLE enrollments ADD COLUMN {column} {definition}')
    meeting_columns={r['name'] for r in c.execute('PRAGMA table_info(meetings)')}
    for column,definition in [('status',"TEXT NOT NULL DEFAULT 'realizada'"),('status_note',"TEXT DEFAULT ''"),('created_by','INTEGER REFERENCES users(id)'),('updated_by','INTEGER REFERENCES users(id)')]:
        if column not in meeting_columns: c.execute(f'ALTER TABLE meetings ADD COLUMN {column} {definition}')
    accounts=[('debora','Debora','Secretaria'),('wesley','Wesley','Proprietário / professor'),('jackeline','Jackeline','Proprietária / professora'),('clovis','Clovis','Professor'),('murilo','Murilo','Professor')]
    for username,full_name,title in accounts:
        if not c.execute('SELECT 1 FROM users WHERE username=?',(username,)).fetchone():
            c.execute('INSERT INTO users(username,full_name,title,password_hash,must_change_password) VALUES(?,?,?,?,1)',
                      (username,full_name,title,generate_password_hash('master')))
    for row in c.execute("SELECT DISTINCT teacher name FROM classes WHERE TRIM(COALESCE(teacher,''))<>'' UNION SELECT full_name name FROM users WHERE active=1 AND title LIKE '%professor%' ").fetchall():
        c.execute('INSERT OR IGNORE INTO teachers(name) VALUES(?)',(row['name'].strip(),))
    default_course=c.execute('SELECT id FROM courses WHERE name=?',(DEFAULT_COURSE_NAME,)).fetchone()
    if not default_course:
        c.execute('INSERT INTO courses(name) VALUES(?)',(DEFAULT_COURSE_NAME,)); default_course_id=c.execute('SELECT last_insert_rowid()').fetchone()[0]
    else: default_course_id=default_course['id']
    if not c.execute('SELECT 1 FROM course_subjects WHERE course_id=? LIMIT 1',(default_course_id,)).fetchone():
        c.executemany('INSERT INTO course_subjects(course_id,name,lesson_count,position) VALUES(?,?,?,?)',[(default_course_id,name,count,index) for index,(name,count) in enumerate(MODULES)])
    c.execute('UPDATE classes SET course_id=? WHERE course_id IS NULL',(default_course_id,))
    for enrollment in c.execute('SELECT id,start_date FROM enrollments').fetchall():
        if not c.execute('SELECT 1 FROM enrollment_status_history WHERE enrollment_id=?',(enrollment['id'],)).fetchone():
            c.execute("INSERT INTO enrollment_status_history(enrollment_id,status,effective_date,note) VALUES(?,'ativa',?,'Matrícula existente')",(enrollment['id'],enrollment['start_date']))
    c.execute('CREATE INDEX IF NOT EXISTS idx_meetings_class_date ON meetings(class_id,meeting_date,status)')
    c.execute('CREATE INDEX IF NOT EXISTS idx_course_subjects_course_position ON course_subjects(course_id,position,id)')
    c.execute('CREATE INDEX IF NOT EXISTS idx_status_history_enrollment_date ON enrollment_status_history(enrollment_id,effective_date,id)')
    c.execute('CREATE INDEX IF NOT EXISTS idx_audit_log_created ON audit_log(created_at DESC)')
    c.commit(); c.close()
init()

def audit(action, entity, entity_id=None, details=None):
    try: user=getattr(g,'current_user',None)
    except RuntimeError: user=None
    actor_id=user['id'] if user else None
    actor_name=user['full_name'] if user else 'Sistema'
    c=db()
    if actor_id and not c.execute('SELECT 1 FROM users WHERE id=?',(actor_id,)).fetchone(): actor_id=None; actor_name='Sistema'
    c.execute('INSERT INTO audit_log(actor_id,actor_name,action,entity,entity_id,details) VALUES(?,?,?,?,?,?)',
                      (actor_id,actor_name,action,entity,entity_id,json.dumps(details or {},ensure_ascii=False,sort_keys=True)))
    c.commit(); c.close()

def enrollment_active_at(enrollment_id, meeting_date):
    c=db(); row=c.execute('SELECT status FROM enrollment_status_history WHERE enrollment_id=? AND effective_date<=? ORDER BY effective_date DESC,id DESC LIMIT 1',(enrollment_id,meeting_date)).fetchone(); c.close()
    return bool(row and row['status']=='ativa')

def modules_for_course(course_id):
    c=db(); rows=c.execute('SELECT name,lesson_count FROM course_subjects WHERE course_id=? ORDER BY position,id',(course_id,)).fetchall(); c.close()
    return [(row['name'],row['lesson_count']) for row in rows]

def modules_for_class(class_id):
    c=db(); row=c.execute('SELECT course_id FROM classes WHERE id=?',(class_id,)).fetchone(); c.close()
    return modules_for_course(row['course_id']) if row and row['course_id'] else list(MODULES)

def courses_with_curriculum():
    c=db(); courses=c.execute('''SELECT c.id,c.name,COUNT(cs.id) subject_count,COALESCE(SUM(cs.lesson_count),0) lesson_total
        FROM courses c LEFT JOIN course_subjects cs ON cs.course_id=c.id GROUP BY c.id ORDER BY c.name''').fetchall()
    result=[]
    for course in courses:
        result.append(dict(id=course['id'],name=course['name'],subject_count=course['subject_count'],lesson_total=course['lesson_total'],modules=[(r['name'],r['lesson_count']) for r in c.execute('SELECT name,lesson_count FROM course_subjects WHERE course_id=? ORDER BY position,id',(course['id'],)).fetchall()]))
    c.close(); return result

def create_backup(kind='manual'):
    if kind not in ('auto','manual','pre_restore'):
        raise ValueError('Tipo de cópia inválido.')
    stamp=datetime.now().strftime('%Y%m%d_%H%M%S')
    path=os.path.join(BACKUP_DIR,f'masterkey_{kind}_{stamp}.db')
    source=sqlite3.connect(DB,timeout=30); target=sqlite3.connect(path,timeout=30)
    try:
        source.backup(target)
    finally:
        target.close(); source.close()
    return path

def available_backups():
    pattern=re.compile(r'^masterkey_(auto|manual|pre_restore)_\d{8}_\d{6}\.db$')
    files=[]
    for name in os.listdir(BACKUP_DIR):
        full=os.path.join(BACKUP_DIR,name)
        if pattern.fullmatch(name) and os.path.isfile(full):
            files.append({'name':name,'size':os.path.getsize(full),'modified':datetime.fromtimestamp(os.path.getmtime(full)).strftime('%d/%m/%Y %H:%M')})
    return sorted(files,key=lambda f:f['name'],reverse=True)

def restore_uploaded_database(upload):
    if not upload or not upload.filename or not upload.filename.lower().endswith('.db'):
        raise ValueError('Escolha um arquivo de backup .db.')
    candidate=os.path.join(BACKUP_DIR,'.restore_candidate_'+secrets.token_hex(6)+'.db')
    upload.save(candidate)
    try:
        check=sqlite3.connect('file:'+candidate.replace('\\','/')+'?mode=ro',uri=True,timeout=20)
        integrity=check.execute('PRAGMA integrity_check').fetchone()[0]
        tables={r[0] for r in check.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        check.close()
        if integrity!='ok' or not {'students','classes','enrollments','meetings','attendance'}.issubset(tables):
            raise ValueError('O arquivo escolhido não parece ser um backup válido do MasterKey.')
        before=create_backup('pre_restore')
        source=sqlite3.connect('file:'+candidate.replace('\\','/')+'?mode=ro',uri=True,timeout=30)
        target=sqlite3.connect(DB,timeout=30)
        try:
            source.backup(target)
        finally:
            target.close(); source.close()
        init()
        audit('restaurou_backup','banco',None,{'backup_origem':os.path.basename(upload.filename),'copia_previa':os.path.basename(before)})
    finally:
        if os.path.exists(candidate): os.remove(candidate)

def prune_automatic_backups(keep=30):
    files=[f for f in available_backups() if f['name'].startswith('masterkey_auto_')]
    for old in files[keep:]:
        try: os.remove(os.path.join(BACKUP_DIR,old['name']))
        except OSError: pass

def automatic_backup_loop():
    while True:
        today=datetime.now().strftime('%Y%m%d')
        exists=any(f['name'].startswith('masterkey_auto_'+today+'_') for f in available_backups())
        if not exists:
            try:
                create_backup('auto'); prune_automatic_backups()
            except Exception:
                app.logger.exception('Falha ao criar backup automático do MasterKey.')
        now=datetime.now(); next_run=now.replace(hour=2,minute=0,second=0,microsecond=0)
        if next_run<=now: next_run+=timedelta(days=1)
        time.sleep(max(60,(next_run-now).total_seconds()))

def get_csrf_token():
    token=session.get('_csrf_token')
    if not token:
        token=secrets.token_urlsafe(32)
        session['_csrf_token']=token
    return token

@app.before_request
def require_login_and_csrf():
    endpoint=request.endpoint or ''
    if request.method=='POST':
        expected=session.get('_csrf_token','')
        submitted=request.form.get('_csrf_token','')
        if not expected or not hmac.compare_digest(expected,submitted):
            abort(400)
    if endpoint in ('login','logout','static'):
        return
    user_id=session.get('user_id')
    if not user_id:
        return redirect(url_for('login'))
    c=db(); user=c.execute('SELECT id,username,full_name,title,must_change_password,active FROM users WHERE id=?',(user_id,)).fetchone(); c.close()
    if not user or not user['active']:
        session.clear()
        return redirect(url_for('login'))
    g.current_user=user
    if user['must_change_password'] and endpoint!='change_password':
        return redirect(url_for('change_password'))

@app.after_request
def prevent_private_page_cache(response):
    if request.endpoint not in ('static',):
        response.headers['Cache-Control']='no-store'
    return response

@app.context_processor
def template_globals():
    return {'current_user':getattr(g,'current_user',None)}

@app.route('/login',methods=['GET','POST'])
def login():
    if session.get('user_id'):
        return redirect(url_for('home'))
    if request.method=='POST':
        username=request.form.get('username','').strip().lower()
        password=request.form.get('password','')
        c=db(); user=c.execute('SELECT id,password_hash,must_change_password,active FROM users WHERE username=?',(username,)).fetchone(); c.close()
        if user and user['active'] and check_password_hash(user['password_hash'],password):
            session.clear(); session['user_id']=user['id']; session.permanent=True
            return redirect(url_for('change_password') if user['must_change_password'] else url_for('home'))
        flash('Usuário ou senha incorretos.')
    return render_template_string('''<!doctype html><html lang="pt-br"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Acesso · MasterKey Gestão Escolar</title><style>:root{--blue:#17447f;--deep:#102f60;--red:#ed1c35;--ink:#202a43;--muted:#68748d}*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;padding:22px;background:linear-gradient(135deg,#edf2fb,#f8f9fc);font:16px/1.5 Arial,sans-serif;color:var(--ink)}.login-card{width:min(440px,100%);background:white;padding:34px;border:1px solid #e2e8f3;border-radius:18px;box-shadow:0 18px 50px #183a8b14}.brand{color:var(--deep);font-weight:800;font-size:28px;letter-spacing:-.5px}.brand span{color:var(--red)}.subtitle{display:block;margin:2px 0 25px;color:var(--muted);font-size:12px;letter-spacing:1px}.login-card h1{margin:0 0 7px;color:var(--deep);font-size:23px}.hint{color:var(--muted);margin:0 0 20px}.msg{background:#fff0f2;color:#a61a2a;border-left:4px solid var(--red);padding:10px 12px;border-radius:7px;margin:12px 0}.field{display:block;margin:13px 0;color:#35415a;font-weight:700;font-size:14px}.field input{display:block;width:100%;margin-top:5px;padding:12px;border:1px solid #cbd5e1;border-radius:8px;font:inherit;font-weight:400}.field input:focus{outline:3px solid #17447f26;border-color:var(--blue)}button{width:100%;margin-top:10px;padding:12px;border:0;border-radius:8px;background:var(--blue);color:white;font:700 16px Arial;cursor:pointer}button:hover{background:var(--deep)}.foot{margin:22px 0 0;text-align:center;color:#8490a5;font-size:12px}</style><section class="login-card"><div class="brand">Master<span>Key</span></div><small class="subtitle">GESTÃO ESCOLAR</small><h1>Entrar no sistema</h1><p class="hint">Use seu usuário e senha para continuar.</p>{% with msgs=get_flashed_messages() %}{% for m in msgs %}<div class="msg">{{m}}</div>{% endfor %}{% endwith %}<form method="post"><input type="hidden" name="_csrf_token" value="{{csrf_token}}"><label class="field">Usuário<input name="username" autocomplete="username" required autofocus></label><label class="field">Senha<input name="password" type="password" autocomplete="current-password" required></label><button>Entrar</button></form><p class="foot">Acesso restrito à equipe MasterKey</p></section></html>''',csrf_token=get_csrf_token())

@app.route('/alterar-senha',methods=['GET','POST'])
def change_password():
    if request.method=='POST':
        current=request.form.get('current_password','')
        new=request.form.get('new_password','')
        confirm=request.form.get('confirm_password','')
        c=db(); user=c.execute('SELECT id,password_hash FROM users WHERE id=?',(session.get('user_id'),)).fetchone()
        if not user or not check_password_hash(user['password_hash'],current):
            c.close(); flash('A senha atual está incorreta.')
        elif len(new)<8:
            c.close(); flash('A nova senha precisa ter pelo menos 8 caracteres.')
        elif new!=confirm:
            c.close(); flash('A confirmação da nova senha não confere.')
        elif new.lower()=='master':
            c.close(); flash('Escolha uma senha diferente da senha inicial.')
        else:
            c.execute('UPDATE users SET password_hash=?,must_change_password=0 WHERE id=?',(generate_password_hash(new),user['id'])); c.commit(); c.close()
            audit('alterou_senha','usuario',user['id'],{'usuario_id':user['id']})
            flash('Senha atualizada com sucesso.'); return redirect(url_for('home'))
    return page('''<section class="card" style="max-width:560px;margin:28px auto"><h2>{% if current_user and current_user['must_change_password'] %}Crie sua senha pessoal{% else %}Alterar senha{% endif %}</h2><p>Por segurança, escolha uma senha pessoal com pelo menos 8 caracteres. Ela não precisa ser igual à senha dos demais usuários.</p><form method="post"><p><input name="current_password" type="password" placeholder="Senha atual" autocomplete="current-password" required></p><p><input name="new_password" type="password" placeholder="Nova senha (mínimo 8 caracteres)" autocomplete="new-password" required minlength="8"></p><p><input name="confirm_password" type="password" placeholder="Confirme a nova senha" autocomplete="new-password" required minlength="8"></p><button>Salvar senha</button></form></section>''')

@app.get('/logout')
def logout():
    session.clear()
    flash('Você saiu do sistema.')
    return redirect(url_for('login'))

def save_student_photo(file, student_id):
    if not file or not file.filename:
        return None
    os.makedirs(PHOTO_DIR, exist_ok=True)
    name=os.path.basename(file.filename).lower()
    ext=os.path.splitext(name)[1]
    data=file.read(3*1024*1024+1)
    valid=(ext=='.jpg' and data.startswith(b'\xff\xd8\xff')) or (ext=='.jpeg' and data.startswith(b'\xff\xd8\xff')) or (ext=='.png' and data.startswith(b'\x89PNG\r\n\x1a\n'))
    if not valid or len(data)>3*1024*1024:
        raise ValueError('Envie uma foto JPG ou PNG de até 3 MB.')
    filename=f'aluno_{student_id}{ext}'
    for oldext in ('.jpg','.jpeg','.png'):
        old=os.path.join(PHOTO_DIR,f'aluno_{student_id}{oldext}')
        if os.path.isfile(old): os.remove(old)
    with open(os.path.join(PHOTO_DIR,filename),'wb') as out: out.write(data)
    return filename

BASE='''<!doctype html><html lang="pt-br"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>MasterKey Gestão Escolar</title>
<style>
:root{--blue:#17447f;--blue-deep:#102f60;--red:#ed1c35;--ink:#202a43;--muted:#68748d;--line:#e2e8f3;--paper:#f4f6fc}
*{box-sizing:border-box}body{font:16px/1.5 Arial,Helvetica,sans-serif;background:var(--paper);color:var(--ink);margin:0}
header{background:linear-gradient(115deg,#17447f,#0d2b58);color:white;padding:17px max(5%,calc((100% - 1160px)/2));display:flex;justify-content:space-between;align-items:center;gap:24px;border-bottom:5px solid var(--red);box-shadow:0 5px 18px #183a8b20}
header b{font-size:25px;display:flex;align-items:baseline;gap:10px;white-space:nowrap;letter-spacing:-.5px}.brand{font-weight:800}.brand-key{color:#ff5262}.brand-subtitle{font-size:12px;font-weight:500;letter-spacing:.7px;opacity:.86}
nav{display:flex;align-items:center;gap:4px;flex-wrap:wrap;justify-content:flex-end}nav a{color:white;margin:0;text-decoration:none;padding:7px 9px;border-radius:9px;font-size:13px;font-weight:600;transition:background .15s,transform .15s}nav a:hover,nav a:focus{background:#ffffff20;color:white;transform:translateY(-1px)}.nav-link{display:inline-flex;align-items:center;gap:7px;white-space:nowrap}.nav-link svg{width:16px;height:16px;flex:none;stroke:currentColor;stroke-width:1.8;fill:none;stroke-linecap:round;stroke-linejoin:round;opacity:.96}.nav-user{display:inline-flex;align-items:center;gap:7px;color:#ffffffd6;font-size:12px;padding:6px 8px;white-space:nowrap}.nav-user svg{width:15px;height:15px;stroke:currentColor;stroke-width:1.8;fill:none;stroke-linecap:round;stroke-linejoin:round}
main{max-width:1160px;margin:30px auto;padding:0 20px}.card{background:white;padding:22px;border:1px solid #e8edf6;border-radius:14px;margin:16px 0;box-shadow:0 5px 18px #183a8b0b}h2{margin:0 0 14px;color:var(--blue-deep);font-size:23px;letter-spacing:-.25px}h3{color:var(--ink)}p{margin:8px 0 14px}
a{color:var(--blue);font-weight:600}input,select,button,textarea{font:inherit;padding:10px 12px;border:1px solid #cbd5e1;border-radius:8px;margin:4px;background:white;color:var(--ink)}input:focus,select:focus,textarea:focus{outline:3px solid #17447f26;border-color:var(--blue)}button,.btn{background:var(--blue);color:white;border:0;cursor:pointer;text-decoration:none;padding:10px 15px;border-radius:8px;display:inline-block;font-weight:700;transition:background .15s,transform .15s}button:hover,.btn:hover{background:var(--blue-deep);color:white;transform:translateY(-1px)}
table{border-collapse:collapse;width:100%;margin-top:12px;background:white;border-radius:8px;overflow:hidden}th,td{text-align:left;padding:11px 12px;border-bottom:1px solid var(--line);vertical-align:top}th{background:#edf2ff;color:#183a9c;font-size:13px;text-transform:uppercase;letter-spacing:.35px}tr:last-child td{border-bottom:0}tr:hover td{background:#f9faff}
.muted{color:var(--muted)}.ok{color:#13785f;font-weight:700}.bad{color:var(--red);font-weight:700}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:12px}.grid>.card{margin:0;padding:18px}.grid>.card h2{font-size:30px;margin:0 0 4px;color:var(--blue)}.msg{background:#e9efff;color:#16378e;border-left:4px solid var(--blue);padding:12px 14px;border-radius:8px;margin:10px 0}form.inline{display:inline}.wide{min-width:210px}.hero{background:linear-gradient(120deg,#17447f,#102f60);color:white;border:0;padding:28px}.hero h2{color:white;font-size:28px}.hero p{color:#eef2ff}.hero .card{color:var(--ink)}.hero .card h2{color:var(--blue)}
.quick-title{margin:24px 2px 10px;font-size:18px;color:var(--ink)}.quick-actions{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:15px;margin:0 0 22px}.action-card{display:flex;align-items:center;gap:14px;min-height:112px;padding:18px;background:white;border:1px solid var(--line);border-left:5px solid var(--blue);border-radius:13px;box-shadow:0 5px 18px #183a8b0b;color:var(--ink);text-decoration:none;transition:transform .15s,box-shadow .15s,border-color .15s}.action-card:hover,.action-card:focus{color:var(--ink);transform:translateY(-2px);box-shadow:0 9px 22px #183a8b18;border-color:#b7c9ea}.action-icon{display:grid;place-items:center;flex:none;width:48px;height:48px;border-radius:13px;background:#eaf0fb;color:var(--blue-deep);font-size:15px;font-weight:800}.action-copy strong{display:block;color:var(--blue-deep);font-size:17px;line-height:1.25}.action-copy small{display:block;margin-top:6px;color:var(--muted);font-size:13px;line-height:1.35}.action-arrow{margin-left:auto;color:var(--blue);font-size:25px;font-weight:400}.action-card.alert-action{border-left-color:var(--red)}.alert-action .action-icon{background:#fff0f2;color:var(--red)}.alert-action .action-copy strong,.alert-action .action-arrow{color:#c91d32}
.module-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(165px,1fr));gap:9px;margin:12px 0}.module-item{padding:11px 13px;border:1px solid var(--line);border-radius:10px;background:#fafbfe}.module-item b{display:block;color:var(--ink);font-size:14px}.module-item small{display:block;margin-top:3px;color:var(--muted)}.module-item.done{background:#f0faf5;border-color:#bfe5d1}.module-item.done small{color:#13785f;font-weight:700}.module-item.pending{background:#fffafb;border-color:#f0d7dc}.module-picker{margin:14px 4px;padding:12px 14px 15px;border:1px solid var(--line);border-radius:12px;background:#f8faff;min-width:0}.module-picker legend{padding:0 7px;color:var(--blue-deep);font-weight:700}.module-choices{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:9px}.module-choice{display:grid;grid-template-columns:24px 1fr;grid-template-rows:auto auto;align-items:center;gap:2px 6px;padding:11px;border:1px solid var(--line);border-radius:10px;background:white;cursor:pointer;transition:border-color .15s,background .15s,box-shadow .15s}.module-choice:hover{border-color:var(--blue)}.module-choice:has(input:checked){border-color:var(--blue);background:#edf3ff;box-shadow:0 0 0 2px #17447f18}.module-choice input[type=radio]{grid-row:1/3;width:17px;height:17px;padding:0;margin:0;accent-color:var(--blue);border:0}.module-choice span{font-weight:700;color:var(--ink)}.module-choice small{grid-column:2;color:var(--muted);font-size:12px}.call-fields{display:flex;flex-wrap:wrap;align-items:center;gap:5px}
.course-progress{min-width:145px}.course-progress-label{display:flex;justify-content:space-between;gap:8px;color:var(--ink);font-size:13px;font-weight:700}.course-progress-label small{color:var(--muted);font-weight:400}.course-progress-track{height:8px;background:#e9eef7;border-radius:99px;overflow:hidden;margin-top:6px}.course-progress-fill{height:100%;background:linear-gradient(90deg,#17447f,#3982d6);border-radius:99px;transition:width .2s}
.student-thumb{width:42px;height:42px;object-fit:cover;border-radius:50%;border:2px solid #e2e8f3;vertical-align:middle}.student-thumb.initials{display:inline-grid;place-items:center;background:#eaf0fb;color:var(--blue);font-weight:700}.photo-input{display:inline-block;color:var(--muted);font-size:14px}
.report-list{display:grid;gap:10px;margin-top:18px}.report-card{background:#fff;border:1px solid var(--line);border-radius:12px;padding:15px 17px;display:grid;grid-template-columns:minmax(150px,1.4fr) minmax(130px,1.2fr) repeat(4,minmax(95px,.8fr)) minmax(140px,1.2fr);gap:12px;align-items:center;box-shadow:0 3px 12px #183a8b08}.report-head{background:#edf2ff;color:#183a7a;border-radius:8px;padding:10px 17px;display:grid;grid-template-columns:minmax(150px,1.4fr) minmax(130px,1.2fr) repeat(4,minmax(95px,.8fr)) minmax(140px,1.2fr);gap:12px;font-size:11px;font-weight:800;letter-spacing:.3px;text-transform:uppercase}.report-head span:not(:first-child),.report-value{text-align:center}.report-name{font-weight:700;color:var(--blue-deep)}.report-class{color:var(--muted);font-size:13px}.report-value small{display:block;color:var(--muted);font-size:11px}.report-pill{display:inline-block;border-radius:999px;padding:5px 9px;background:#eef2f8;color:#4b5870;font-size:12px;font-weight:700;white-space:nowrap}.report-pill.good{background:#e9f7ef;color:#13785f}.report-pill.bad{background:#fff0f2;color:#cf2438}.report-alert{font-size:12px;color:#bd2436;font-weight:700;line-height:1.35}.report-actions{display:flex;flex-wrap:wrap;gap:8px;margin:12px 0}.report-actions .btn{font-size:14px}
.user-badge{color:#ffffffc9;font-size:13px;padding:5px 9px}
@media(max-width:760px){header{display:block;padding:16px 20px}header b{font-size:23px}nav{justify-content:flex-start;margin-top:12px;overflow-x:auto;flex-wrap:nowrap}nav a{white-space:nowrap;padding:8px 10px}main{margin:18px auto;padding:0 12px}.card{padding:17px;margin:12px 0}.hero{padding:22px 17px}h2{font-size:21px}table{font-size:14px}.scroll{overflow:auto}input,select{max-width:100%}.quick-title{margin-top:20px}.quick-actions{grid-template-columns:1fr;gap:10px}.action-card{min-height:90px;padding:16px}}
@media(max-width:1050px){.report-head{display:none}.report-card{grid-template-columns:repeat(3,minmax(0,1fr));gap:13px}.report-name-block{grid-column:span 3}.report-value{text-align:left}.report-alert-block{grid-column:span 2}}
@media(max-width:560px){.report-card{grid-template-columns:repeat(2,minmax(0,1fr));padding:13px}.report-name-block{grid-column:span 2}.report-alert-block{grid-column:span 2}}
</style>
<header><b><span class="brand">Master<span class="brand-key">Key</span></span><small class="brand-subtitle">GESTÃO ESCOLAR</small></b><nav><a class="nav-link" href="/" aria-label="Início"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m3 10 9-7 9 7v10a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1z"/></svg>Início</a><a class="nav-link" href="/alunos" aria-label="Alunos"><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="9" cy="8" r="4"/><path d="M2 21v-2a7 7 0 0 1 14 0v2zM17 4a4 4 0 0 1 0 8M19 14a6 6 0 0 1 3 5v2h-4"/></svg>Alunos</a><a class="nav-link" href="/cursos" aria-label="Cursos"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 4h16v16H4zM8 8h8M8 12h8M8 16h5"/></svg>Cursos</a><a class="nav-link" href="/turmas" aria-label="Turmas"><svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="4" width="8" height="7" rx="1"/><rect x="13" y="4" width="8" height="7" rx="1"/><rect x="3" y="13" width="8" height="7" rx="1"/><rect x="13" y="13" width="8" height="7" rx="1"/></svg>Turmas</a><a class="nav-link" href="/chamadas" aria-label="Chamadas"><svg viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="4" width="14" height="17" rx="2"/><path d="M9 4V2h6v2M8 12l2.5 2.5L16 9"/></svg>Chamadas</a><a class="nav-link" href="/alertas" aria-label="Alertas"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M10.3 4.3 2.6 18a2 2 0 0 0 1.7 3h15.4a2 2 0 0 0 1.7-3L13.7 4.3a2 2 0 0 0-3.4 0z"/><path d="M12 9v5m0 3h.01"/></svg>Alertas</a><a class="nav-link" href="/relatorios" aria-label="Relatórios"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 3v18h18M8 16v-5m5 5V6m5 10V9"/></svg>Relatórios</a>{% if current_user %}<a class="nav-link" href="/professores" aria-label="Professores"><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="9" cy="8" r="4"/><path d="M2 21v-2a7 7 0 0 1 14 0v2zM18 8h4m-2-2v4"/></svg>Professores</a><a class="nav-link" href="/usuarios" aria-label="Usuários"><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="9" cy="8" r="4"/><path d="M2 21v-2a7 7 0 0 1 14 0v2zM17 8h5m-2.5-2.5v5"/></svg>Usuários</a><a class="nav-link" href="/historico-alteracoes" aria-label="Alterações"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5m4-1v5l3 2"/></svg>Alterações</a><a class="nav-link" href="/backup" aria-label="Backup"><svg viewBox="0 0 24 24" aria-hidden="true"><ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v6c0 1.7 3.6 3 8 3 1.3 0 2.6-.1 3.7-.4M4 11v6c0 1.7 3.6 3 8 3 1.6 0 3.1-.2 4.4-.6M18 14v7m-3-3 3 3 3-3"/></svg>Backup</a><span class="nav-user"><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/></svg>{{current_user['full_name']}}</span><a class="nav-link" href="/alterar-senha" aria-label="Minha senha"><svg viewBox="0 0 24 24" aria-hidden="true"><rect x="4" y="10" width="16" height="11" rx="2"/><path d="M8 10V7a4 4 0 1 1 8 0v3m-4 4v3"/></svg>Minha senha</a><a class="nav-link" href="/logout" aria-label="Sair"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M10 17l5-5-5-5m5 5H3"/><path d="M12 3h6a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-6"/></svg>Sair</a>{% endif %}</nav></header><main>{% with msgs=get_flashed_messages() %}{% for m in msgs %}<div class="msg">{{m}}</div>{% endfor %}{% endwith %}{{body|safe}}</main><script>(()=>{const token={{csrf_token|tojson}};document.querySelectorAll('form[method="post"]').forEach(form=>{const field=document.createElement('input');field.type='hidden';field.name='_csrf_token';field.value=token;form.appendChild(field)});})();</script></html>'''
def page(body, **ctx):
    body_html=render_template_string(body,**ctx)
    return render_template_string(BASE,body=body_html,csrf_token=get_csrf_token(),current_user=getattr(g,'current_user',None))
def progress(student_id,class_id,start_date,entry_module='Windows',enrollment_id=None):
    modules=modules_for_class(class_id)
    c=db()
    if enrollment_id is None:
        e=c.execute('SELECT id FROM enrollments WHERE student_id=? AND class_id=? ORDER BY id DESC LIMIT 1',(student_id,class_id)).fetchone()
        enrollment_id=e['id'] if e else None
    sql='''SELECT m.id,m.meeting_date,m.module,m.lesson,a.mark FROM meetings m
           LEFT JOIN attendance a ON a.meeting_id=m.id AND a.student_id=?
           WHERE m.class_id=? AND m.meeting_date>=? AND m.status='realizada' '''
    args=[student_id,class_id,start_date]
    if enrollment_id:
        sql+=" AND (SELECT h.status FROM enrollment_status_history h WHERE h.enrollment_id=? AND h.effective_date<=m.meeting_date ORDER BY h.effective_date DESC,h.id DESC LIMIT 1)='ativa'"
        args.append(enrollment_id)
    sql+=' ORDER BY m.meeting_date,m.id'
    rows=c.execute(sql,args).fetchall()
    total=len(rows); present=sum(r['mark']=='P' for r in rows); streak=0; failed=False
    for r in rows:
        if r['mark']=='F': streak+=1; failed=failed or streak>=3
        else: streak=0
    pct=round(100*present/total) if total else 0
    module_states={r['module']:r['status'] for r in c.execute('SELECT module,status FROM module_progress WHERE enrollment_id=?',(enrollment_id,)).fetchall()} if enrollment_id else {}
    c.close()
    if len(module_states)==len(modules): expected={(n,k) for n,q in modules for k in range(1,q+1)}
    else:
        start=next((i for i,(n,_) in enumerate(modules) if n==entry_module),0)
        expected={(n,k) for n,q in modules[start:] for k in range(1,q+1)}
    done={(r['module'],r['lesson']) for r in rows if r['mark']=='P' and (r['module'],r['lesson']) in expected}
    for module,status in module_states.items():
        if status=='Concluído': done.update((module,k) for k in range(1,dict(modules).get(module,0)+1))
    delivered={(r['module'],r['lesson']) for r in rows if (r['module'],r['lesson']) in expected}
    complete=expected.issubset(done)
    ready=expected.issubset(delivered) and all(r['mark'] for r in rows)
    status='Reprovado' if failed else ('Aprovado' if ready and pct>=70 else 'Em andamento')
    return total,present,pct,status,len(done),len(expected),complete,streak

def certificate_eligibility(enrollment_id):
    c=db()
    enrollment=c.execute('''SELECT e.*,s.name student,cl.name class_name,cl.course_id,co.name course_name
        FROM enrollments e JOIN students s ON s.id=e.student_id JOIN classes cl ON cl.id=e.class_id
        LEFT JOIN courses co ON co.id=cl.course_id WHERE e.id=?''',(enrollment_id,)).fetchone()
    if not enrollment:
        c.close(); return None
    modules=[(r['name'],r['lesson_count']) for r in c.execute(
        'SELECT name,lesson_count FROM course_subjects WHERE course_id=? ORDER BY position,id',(enrollment['course_id'],)).fetchall()]
    if not modules: modules=list(MODULES)
    grade_rows=c.execute('SELECT module,score,graded_at FROM module_grades WHERE enrollment_id=?',(enrollment_id,)).fetchall()
    c.close()
    grades={r['module'].casefold():dict(r) for r in grade_rows}
    total,present,pct,status,_,_,_,streak=progress(enrollment['student_id'],enrollment['class_id'],enrollment['start_date'],enrollment['entry_module'],enrollment_id)
    done,target,_=course_completion(enrollment_id,enrollment['student_id'],enrollment['class_id'],enrollment['start_date'])
    missing=[name for name,_ in modules if name.casefold() not in grades]
    below=[name for name,_ in modules if name.casefold() in grades and grades[name.casefold()]['score']<7]
    scores=[grades[name.casefold()]['score'] for name,_ in modules if name.casefold() in grades]
    average=sum(scores)/len(scores) if scores else 0
    if status=='Reprovado': reason='Reprovado por três faltas consecutivas.'
    elif done<target: reason=f'Conclua todas as aulas do curso ({done}/{target}).'
    elif missing: reason='Lance as notas de todas as matérias.'
    elif below: reason='Há matéria com nota abaixo da média mínima 7.'
    elif status!='Aprovado': reason='A aprovação por frequência exige pelo menos 70% e não permite três faltas consecutivas.'
    else: reason='Todos os critérios de conclusão foram atendidos.'
    return dict(enrollment_id=enrollment_id,student_id=enrollment['student_id'],student=enrollment['student'],class_name=enrollment['class_name'],
        course_name=enrollment['course_name'] or DEFAULT_COURSE_NAME,modules=modules,grades=grades,missing=missing,below=below,
        present=present,total=total,pct=pct,status=status,streak=streak,done=done,target=target,average=average,eligible=not missing and not below and done>=target and status=='Aprovado',reason=reason)

def course_completion(enrollment_id,student_id,class_id,start_date):
    modules=modules_for_class(class_id)
    c=db()
    rows=c.execute('''SELECT DISTINCT m.module,m.lesson FROM meetings m
        WHERE m.class_id=? AND m.meeting_date>=? AND m.status='realizada'
        AND (SELECT h.status FROM enrollment_status_history h WHERE h.enrollment_id=? AND h.effective_date<=m.meeting_date ORDER BY h.effective_date DESC,h.id DESC LIMIT 1)='ativa' ''',
        (class_id,start_date,enrollment_id)).fetchall()
    saved=c.execute("SELECT module FROM module_progress WHERE enrollment_id=? AND status='Concluído'",(enrollment_id,)).fetchall(); c.close()
    valid={(module,lesson) for module,count in modules for lesson in range(1,count+1)}
    done={(r['module'],r['lesson']) for r in rows if (r['module'],r['lesson']) in valid}
    for row in saved:
        done.update((row['module'],lesson) for lesson in range(1,dict(modules).get(row['module'],0)+1))
    total=sum(count for _,count in modules)
    return len(done),total,round(len(done)*100/total) if total else 0

def module_summary(enrollment_id,student_id,class_id,start_date):
    modules=modules_for_class(class_id)
    c=db(); saved={r['module']:r['status'] for r in c.execute('SELECT module,status FROM module_progress WHERE enrollment_id=?',(enrollment_id,)).fetchall()}
    marks=c.execute('''SELECT m.module,m.lesson,a.mark FROM meetings m LEFT JOIN attendance a ON a.meeting_id=m.id AND a.student_id=?
                       WHERE m.class_id=? AND m.meeting_date>=? AND m.status='realizada'
                       AND (SELECT h.status FROM enrollment_status_history h WHERE h.enrollment_id=? AND h.effective_date<=m.meeting_date ORDER BY h.effective_date DESC,h.id DESC LIMIT 1)='ativa' ''',
                    (student_id,class_id,start_date,enrollment_id)).fetchall(); c.close()
    delivered={(r['module'],r['lesson']) for r in marks if 1<=r['lesson']<=dict(modules).get(r['module'],0)}; out=[]
    for module,count in modules:
        done_count=sum(1 for n,k in delivered if n==module)
        complete=saved.get(module)=='Concluído' or done_count>=count
        state='Concluído' if complete else (f'Em andamento ({done_count}/{count})' if done_count else 'Pendente')
        out.append(dict(name=module,status=state,complete=complete))
    return out

def alert_for(total,pct,status,streak):
    alerts=[]
    if status!='Aprovado' and total>=4:
        if pct<70: alerts.append('Abaixo do mínimo de 70%')
        elif pct<=75: alerts.append('Próximo do mínimo de 70%')
    if streak==2: alerts.append('Duas faltas seguidas')
    return ' · '.join(alerts)

@app.route('/usuarios',methods=['GET','POST'])
def users_page():
    if request.method=='POST':
        username=request.form.get('username','').strip().lower()
        full_name=request.form.get('full_name','').strip()
        title=request.form.get('title','').strip()
        if not re.fullmatch(r'[a-z0-9._-]{3,30}',username) or not full_name:
            flash('Informe nome e um usuário com 3 a 30 letras, números, ponto, hífen ou sublinhado.')
        else:
            c=db()
            try:
                c.execute('INSERT INTO users(username,full_name,title,password_hash,must_change_password,active) VALUES(?,?,?,?,1,1)',
                          (username,full_name,title,generate_password_hash('master')))
                uid=c.execute('SELECT last_insert_rowid()').fetchone()[0]; c.commit(); c.close()
                audit('criou_usuario','usuario',uid,{'username':username,'nome':full_name})
                flash(f'Usuário {username} criado. A senha inicial é master e deverá ser trocada no primeiro acesso.')
            except sqlite3.IntegrityError:
                c.close(); flash('Esse nome de usuário já está cadastrado.')
        return redirect(url_for('users_page'))
    c=db(); users=c.execute('SELECT id,username,full_name,title,active,must_change_password,created_at FROM users ORDER BY full_name').fetchall(); c.close()
    return page('''<section class="card"><h2>Usuários da equipe</h2><p>Todos têm acesso completo. Contas desativadas e registros antigos são mantidos no histórico.</p><h3>Criar usuário</h3><form method="post"><input name="full_name" placeholder="Nome completo" required><input name="username" placeholder="Usuário (ex.: professor1)" required><input name="title" placeholder="Função (opcional)"><button>Criar com senha inicial master</button></form></section><section class="card"><h2>Contas cadastradas</h2><div class="scroll"><table><tr><th>Nome</th><th>Usuário</th><th>Função</th><th>Acesso</th><th>Senha</th><th>Ações</th></tr>{% for u in users %}<tr><td>{{u.full_name}}</td><td>{{u.username}}</td><td>{{u.title}}</td><td>{{'Ativo' if u.active else 'Desativado'}}</td><td>{{'Trocar no próximo acesso' if u.must_change_password else 'Senha pessoal'}}</td><td><form method="post" action="/usuarios/{{u.id}}/acao" class="inline"><button name="action" value="reset">Redefinir para master</button>{% if u.id!=current_id %}<button name="action" value="{{'deactivate' if u.active else 'activate'}}">{{'Desativar' if u.active else 'Reativar'}}</button>{% endif %}</form></td></tr>{% endfor %}</table></div><p class="muted">Redefinir coloca a senha inicial master e exige uma nova troca no próximo login.</p></section>''',users=users,current_id=g.current_user['id'])

@app.post('/usuarios/<int:uid>/acao')
def user_action(uid):
    action=request.form.get('action','')
    c=db(); target=c.execute('SELECT id,username,full_name,active FROM users WHERE id=?',(uid,)).fetchone()
    if not target: c.close(); flash('Usuário não encontrado.'); return redirect(url_for('users_page'))
    if action=='reset':
        c.execute("UPDATE users SET password_hash=?,must_change_password=1,active=1 WHERE id=?",(generate_password_hash('master'),uid)); c.commit(); c.close()
        audit('redefiniu_senha','usuario',uid,{'username':target['username']}); flash(f'A senha de {target["full_name"]} foi redefinida para master.')
    elif action in ('activate','deactivate'):
        if uid==g.current_user['id'] and action=='deactivate': c.close(); flash('Você não pode desativar a própria conta.'); return redirect(url_for('users_page'))
        active_count=c.execute('SELECT COUNT(*) n FROM users WHERE active=1').fetchone()['n']
        if action=='deactivate' and active_count<=1: c.close(); flash('Mantenha pelo menos uma conta ativa.'); return redirect(url_for('users_page'))
        active=1 if action=='activate' else 0
        c.execute('UPDATE users SET active=? WHERE id=?',(active,uid)); c.commit(); c.close()
        audit('ativou_usuario' if active else 'desativou_usuario','usuario',uid,{'username':target['username']})
        flash(f'Conta de {target["full_name"]} '+('ativada.' if active else 'desativada.'))
    else:
        c.close(); flash('Ação inválida.')
    return redirect(url_for('users_page'))

@app.get('/historico-alteracoes')
def audit_page():
    q=request.args.get('q','').strip(); c=db()
    rows=c.execute('''SELECT actor_name,action,entity,entity_id,details,created_at FROM audit_log
                      WHERE actor_name LIKE ? OR action LIKE ? OR entity LIKE ? ORDER BY id DESC LIMIT 300''',('%'+q+'%','%'+q+'%','%'+q+'%')).fetchall(); c.close()
    return page('''<section class="card"><h2>Histórico de alterações</h2><p>Mostra quem alterou chamadas, matrículas, usuários e cadastros, com data e horário.</p><form method="get"><input name="q" value="{{q}}" placeholder="Buscar usuário ou ação"><button>Buscar</button> <a href="/historico-alteracoes">Limpar</a></form><div class="scroll"><table><tr><th>Data e hora</th><th>Usuário</th><th>Ação</th><th>Registro</th><th>Detalhes</th></tr>{% for x in rows %}<tr><td>{{x.created_at}}</td><td>{{x.actor_name}}</td><td>{{x.action}}</td><td>{{x.entity}}{% if x.entity_id %} #{{x.entity_id}}{% endif %}</td><td>{{x.details}}</td></tr>{% else %}<tr><td colspan="5">Ainda não há alterações registradas.</td></tr>{% endfor %}</table></div><p class="muted">Exibindo até 300 registros mais recentes.</p></section>''',rows=rows,q=q)

ENROLLMENT_STATUSES={'ativa':'Ativa','pausada':'Pausada','transferida':'Transferida','desistente':'Desistente','concluida':'Concluída'}

@app.route('/matricula/<int:eid>/situacao',methods=['GET','POST'])
def enrollment_status_page(eid):
    c=db(); enrollment=c.execute('''SELECT e.*,s.name student,cl.name class_name FROM enrollments e JOIN students s ON s.id=e.student_id JOIN classes cl ON cl.id=e.class_id WHERE e.id=?''',(eid,)).fetchone()
    if not enrollment: c.close(); return 'Matrícula não encontrada',404
    if request.method=='POST':
        status=request.form.get('status',''); effective=request.form.get('effective_date',''); note=request.form.get('note','').strip()
        if status not in ENROLLMENT_STATUSES or not effective or effective<enrollment['start_date'] or effective>date.today().isoformat():
            c.close(); flash('Confira a situação e a data. A data não pode ser anterior à matrícula.'); return redirect(url_for('enrollment_status_page',eid=eid))
        c.execute('INSERT INTO enrollment_status_history(enrollment_id,status,effective_date,note,changed_by) VALUES(?,?,?,?,?)',
                  (eid,status,effective,note,g.current_user['id']))
        c.execute('UPDATE enrollments SET status=?,status_changed_at=?,status_note=? WHERE id=?',(status,effective,note,eid))
        c.commit(); c.close(); audit('alterou_situacao_matricula','matricula',eid,{'situacao':status,'data_efetiva':effective,'observacao':note})
        flash('Situação da matrícula atualizada.'); return redirect(url_for('class_detail',cid=enrollment['class_id']))
    history=c.execute('SELECT status,effective_date,note,changed_by,created_at FROM enrollment_status_history WHERE enrollment_id=? ORDER BY effective_date DESC,id DESC',(eid,)).fetchall()
    c.close()
    return page('''<section class="card" style="max-width:720px"><h2>Situação da matrícula</h2><p><b>{{e.student}}</b> · {{e.class_name}}</p><p>Situação atual: <b>{{labels.get(e.status,e.status)}}</b></p><form method="post"><p><label>Nova situação <select name="status">{% for key,label in labels.items() %}<option value="{{key}}" {% if e.status==key %}selected{% endif %}>{{label}}</option>{% endfor %}</select></label></p><p><label>Válida a partir de <input type="date" name="effective_date" value="{{today}}" min="{{e.start_date}}" max="{{today}}" required></label></p><p><textarea name="note" rows="3" placeholder="Observação opcional">{{e.status_note}}</textarea></p><button>Salvar situação</button> <a class="btn" href="/turmas/{{e.class_id}}">Voltar à turma</a></form></section><section class="card"><h3>Histórico de situações</h3><table><tr><th>Data efetiva</th><th>Situação</th><th>Observação</th></tr>{% for h in history %}<tr><td>{{h.effective_date}}</td><td>{{labels.get(h.status,h.status)}}</td><td>{{h.note}}</td></tr>{% endfor %}</table></section>''',e=enrollment,history=history,labels=ENROLLMENT_STATUSES,today=date.today().isoformat())

@app.get('/')
def home():
    c=db(); students=c.execute('SELECT COUNT(*) n FROM students').fetchone()['n']; classes=c.execute('SELECT COUNT(*) n FROM classes').fetchone()['n']; meetings=c.execute("SELECT COUNT(*) n FROM meetings WHERE status='realizada'").fetchone()['n']; c.close()
    c=db(); enrollments=c.execute("SELECT e.id,e.student_id,e.class_id,e.start_date,e.entry_module,s.name student,cl.name class_name FROM enrollments e JOIN students s ON s.id=e.student_id JOIN classes cl ON cl.id=e.class_id WHERE e.status='ativa' ORDER BY s.name").fetchall(); pending=c.execute("SELECT m.id,m.meeting_date,m.module,m.lesson,cl.name class_name FROM meetings m JOIN classes cl ON cl.id=m.class_id WHERE m.status='prevista' AND m.meeting_date<? ORDER BY m.meeting_date",(date.today().isoformat(),)).fetchall(); c.close(); alerts=[]
    for e in enrollments:
        total,present,pct,status,done,target,complete,streak=progress(e['student_id'],e['class_id'],e['start_date'],e['entry_module'],e['id']); alert=alert_for(total,pct,status,streak)
        if alert: alerts.append((e['student_id'],e['student'],e['class_name'],alert,pct))
    courses=courses_with_curriculum()
    return page('''<section class="card hero"><h2>Bem-vindo ao MasterKey</h2><p>Controle de Turmas MasterKey</p><div class="grid"><div class="card"><h2>{{students}}</h2>alunos cadastrados</div><div class="card"><h2>{{classes}}</h2>turmas</div><div class="card"><h2>{{meetings}}</h2>aulas registradas</div><div class="card"><h2 class="{{'bad' if alerts else ''}}">{{alerts|length}}</h2>alertas de acompanhamento</div></div></section>{% if pending %}<section class="card"><h2>Aulas planejadas que precisam de atualização</h2><p>Estas datas já passaram e ainda estão marcadas como previstas. Registre a chamada ou marque como cancelada.</p><table><tr><th>Data</th><th>Turma</th><th>Aula</th><th></th></tr>{% for m in pending %}<tr><td>{{m.meeting_date}}</td><td>{{m.class_name}}</td><td>{{m.module}} · aula {{m.lesson}}</td><td><a href="/chamada/{{m.id}}">Atualizar</a></td></tr>{% endfor %}</table></section>{% endif %}<h2 class="quick-title">Acesso rápido</h2><section class="quick-actions"><a class="action-card" href="/chamadas/nova"><span class="action-icon">01</span><span class="action-copy"><strong>Fazer chamada</strong><small>Registrar presenças e faltas da aula</small></span><span class="action-arrow">→</span></a><a class="action-card" href="/relatorios"><span class="action-icon">02</span><span class="action-copy"><strong>Situação dos alunos</strong><small>Consultar frequência e andamento do curso</small></span><span class="action-arrow">→</span></a><a class="action-card alert-action" href="/alertas"><span class="action-icon">03</span><span class="action-copy"><strong>Ver alertas</strong><small>Acompanhar frequência e faltas seguidas</small></span><span class="action-arrow">→</span></a></section>{% if alerts %}<section class="card"><h2>Alunos para acompanhar</h2><table><tr><th>Aluno</th><th>Turma</th><th>Alerta</th><th>Frequência</th></tr>{% for a in alerts %}<tr><td><a href="/aluno/{{a[0]}}">{{a[1]}}</a></td><td>{{a[2]}}</td><td class="bad">{{a[3]}}</td><td>{{a[4]}}%</td></tr>{% endfor %}</table></section>{% endif %}<section class="card"><h2>Cursos</h2>{% for course in courses %}<h3>{{course.name}} · {{course.lesson_total}} aulas</h3><p><a class="btn" href="/cursos/{{course.id}}/editar">Editar curso e grade</a></p><p>{% for n,q in course.modules %}<span class="wide">{{n}}: {{q}} aula(s)</span><br>{% endfor %}</p>{% else %}<a href="/cursos">Cadastre o primeiro curso</a>{% endfor %}</section>''',students=students,classes=classes,meetings=meetings,courses=courses,alerts=alerts,pending=pending)

@app.route('/cursos',methods=['GET','POST'])
def courses_page():
    if request.method=='POST':
        name=request.form.get('name','').strip(); subjects=request.form.getlist('subject_name'); counts=request.form.getlist('lesson_count'); cleaned=[]; seen=set(); error=''
        if not name: error='Informe o nome do curso.'
        elif len(name)>120: error='O nome do curso deve ter até 120 caracteres.'
        elif len(subjects)!=len(counts): error='Confira as disciplinas e as quantidades de aulas.'
        else:
            for subject,count in zip(subjects,counts):
                subject=subject.strip(); count=count.strip()
                if not subject and not count: continue
                if not subject or not count: error='Preencha o nome e a quantidade de aulas de cada disciplina.'; break
                if len(subject)>100: error='O nome da disciplina deve ter até 100 caracteres.'; break
                try: lessons=int(count)
                except ValueError: error='A quantidade de aulas deve ser um número inteiro positivo.'; break
                if lessons<1 or lessons>500: error='Cada disciplina deve ter entre 1 e 500 aulas.'; break
                key=subject.casefold()
                if key in seen: error='Não repita o nome de uma disciplina no mesmo curso.'; break
                seen.add(key); cleaned.append((subject,lessons))
            if not error and not cleaned: error='Cadastre pelo menos uma disciplina.'
            if not error and sum(q for _,q in cleaned)>2000: error='A grade não pode ultrapassar 2.000 aulas no total.'
        if error: flash(error); return redirect(url_for('courses_page'))
        c=db()
        try:
            c.execute('INSERT INTO courses(name) VALUES(?)',(name,)); course_id=c.execute('SELECT last_insert_rowid()').fetchone()[0]
            c.executemany('INSERT INTO course_subjects(course_id,name,lesson_count,position) VALUES(?,?,?,?)',[(course_id,subject,count,index) for index,(subject,count) in enumerate(cleaned)])
            c.commit(); c.close(); audit('criou_curso','curso',course_id,{'nome':name,'disciplinas':cleaned,'total_aulas':sum(q for _,q in cleaned)}); flash('Curso e grade curricular cadastrados.')
        except sqlite3.IntegrityError:
            c.rollback(); c.close(); flash('Já existe um curso com esse nome.')
        return redirect(url_for('courses_page'))
    courses=courses_with_curriculum()
    return page('''<section class="card"><h2>Cadastrar curso</h2><p>Informe o nome e as disciplinas com a quantidade de aulas prevista em cada uma.</p><form method="post" id="course-form"><p><input name="name" placeholder="Nome do curso" maxlength="120" required></p><h3>Grade curricular</h3><div id="subject-rows"><div class="subject-row"><input name="subject_name" placeholder="Nome da disciplina" maxlength="100" required><input name="lesson_count" type="number" min="1" max="500" step="1" placeholder="Aulas" required></div></div><button type="button" class="btn secondary" onclick="addSubject()">+ Adicionar disciplina</button><p><button type="submit">Salvar curso e grade</button></p></form><p class="muted">A quantidade cadastrada define as aulas disponíveis para chamadas e o total usado no acompanhamento do curso.</p></section><section class="card"><h2>Cursos cadastrados</h2>{% for course in courses %}<article class="course-card"><div class="course-card-head"><div><h3>{{course.name}}</h3><span>{{course.lesson_total}} aulas · {{course.subject_count}} disciplinas</span></div><a class="btn" href="/cursos/{{course.id}}/editar">Editar curso e grade</a></div><div class="module-grid">{% for subject,count in course.modules %}<div class="module-item"><b>{{subject}}</b><small>{{count}} aula(s)</small></div>{% endfor %}</div></article>{% else %}<p class="muted">Nenhum curso cadastrado.</p>{% endfor %}<p class="muted">Alterações na grade valem para todas as turmas ligadas ao curso. Chamadas, notas e histórico existentes são protegidos.</p></section><script>function addSubject(){let row=document.createElement('div');row.className='subject-row';row.innerHTML='<input name="subject_name" placeholder="Nome da disciplina" maxlength="100" required><input name="lesson_count" type="number" min="1" max="500" step="1" placeholder="Aulas" required><button type="button" class="remove-subject" onclick="this.parentElement.remove()" aria-label="Remover disciplina">Remover</button>';document.querySelector('#subject-rows').appendChild(row)}</script>''',courses=courses)

@app.route('/cursos/<int:course_id>/editar',methods=['GET','POST'])
def edit_course(course_id):
    c=db(); course=c.execute('SELECT * FROM courses WHERE id=?',(course_id,)).fetchone()
    if not course: c.close(); return 'Curso não encontrado.',404
    existing=c.execute('SELECT name,lesson_count FROM course_subjects WHERE course_id=? ORDER BY position,id',(course_id,)).fetchall()
    if request.method=='POST':
        name=request.form.get('name','').strip(); names=request.form.getlist('subject_name'); counts=request.form.getlist('lesson_count'); cleaned=[]; seen=set(); error=''
        if not name or len(name)>120: error='Informe um nome para o curso com até 120 caracteres.'
        elif len(names)!=len(counts): error='Confira os nomes das disciplinas e as quantidades de aulas.'
        for subject,count in zip(names,counts):
            if error: break
            subject=subject.strip(); count=count.strip()
            if not subject and not count: continue
            if not subject or not count: error='Preencha o nome e a quantidade de aulas de cada disciplina.'; break
            if len(subject)>100: error='O nome de cada disciplina deve ter até 100 caracteres.'; break
            try: lessons=int(count)
            except ValueError: error='A quantidade de aulas deve ser um número inteiro positivo.'; break
            if lessons<1 or lessons>500: error='Cada disciplina deve ter entre 1 e 500 aulas.'; break
            key=subject.casefold()
            if key in seen: error='Não repita o nome de uma disciplina no mesmo curso.'; break
            seen.add(key); cleaned.append((subject,lessons))
        if not error and not cleaned: error='O curso precisa ter ao menos uma disciplina.'
        if not error and sum(q for _,q in cleaned)>2000: error='A grade não pode ultrapassar 2.000 aulas no total.'
        duplicate=c.execute('SELECT 1 FROM courses WHERE name=? COLLATE NOCASE AND id<>?',(name,course_id)).fetchone()
        if not error and duplicate: error='Já existe outro curso com esse nome.'
        old_by_key={row['name'].casefold():row for row in existing}; new_by_key={subject.casefold():(subject,count) for subject,count in cleaned}
        if not error:
            for key,old in old_by_key.items():
                replacement=new_by_key.get(key)
                refs=c.execute('''SELECT
                    (SELECT COUNT(*) FROM meetings m JOIN classes cl ON cl.id=m.class_id WHERE cl.course_id=? AND lower(m.module)=lower(?))+
                    (SELECT COUNT(*) FROM module_progress mp JOIN enrollments e ON e.id=mp.enrollment_id JOIN classes cl ON cl.id=e.class_id WHERE cl.course_id=? AND lower(mp.module)=lower(?))+
                    (SELECT COUNT(*) FROM module_grades mg JOIN enrollments e ON e.id=mg.enrollment_id JOIN classes cl ON cl.id=e.class_id WHERE cl.course_id=? AND lower(mg.module)=lower(?))''',(course_id,old['name'],course_id,old['name'],course_id,old['name'])).fetchone()[0]
                if refs and replacement is None: error=f'Não é possível remover {old["name"]}: já há chamadas, progresso ou notas registrados.'; break
                if refs and replacement and replacement[0]!=old['name']: error=f'Não é possível renomear {old["name"]}: já há registros vinculados a essa disciplina.'; break
                if refs and replacement and replacement[1]<old['lesson_count']:
                    max_lesson=c.execute('SELECT MAX(m.lesson) FROM meetings m JOIN classes cl ON cl.id=m.class_id WHERE cl.course_id=? AND lower(m.module)=lower(?)',(course_id,old['name'])).fetchone()[0] or 0
                    completed=c.execute("SELECT COUNT(*) FROM module_progress mp JOIN enrollments e ON e.id=mp.enrollment_id JOIN classes cl ON cl.id=e.class_id WHERE cl.course_id=? AND lower(mp.module)=lower(?) AND mp.status='Concluído'",(course_id,old['name'])).fetchone()[0]
                    graded=c.execute('SELECT COUNT(*) FROM module_grades mg JOIN enrollments e ON e.id=mg.enrollment_id JOIN classes cl ON cl.id=e.class_id WHERE cl.course_id=? AND lower(mg.module)=lower(?)',(course_id,old['name'])).fetchone()[0]
                    if replacement[1]<max_lesson or completed or graded: error=f'Não é possível reduzir as aulas de {old["name"]}: a quantidade atual já tem histórico associado.'; break
        if error:
            c.close(); flash(error); return redirect(url_for('edit_course',course_id=course_id))
        try:
            c.execute('UPDATE courses SET name=? WHERE id=?',(name,course_id))
            for position,(subject,count) in enumerate(cleaned):
                old=old_by_key.get(subject.casefold())
                if old:
                    c.execute('UPDATE course_subjects SET name=?,lesson_count=?,position=? WHERE course_id=? AND lower(name)=lower(?)',(subject,count,position,course_id,old['name']))
                else:
                    c.execute('INSERT INTO course_subjects(course_id,name,lesson_count,position) VALUES(?,?,?,?)',(course_id,subject,count,position))
            for key,old in old_by_key.items():
                if key not in new_by_key: c.execute('DELETE FROM course_subjects WHERE course_id=? AND name=?',(course_id,old['name']))
            c.commit(); c.close(); audit('editou_grade_curso','curso',course_id,{'nome':name,'disciplinas':cleaned}); flash('Curso e grade curricular atualizados.'); return redirect(url_for('courses_page'))
        except sqlite3.IntegrityError:
            c.rollback(); c.close(); flash('Não foi possível salvar: confira nomes repetidos e chamadas vinculadas.'); return redirect(url_for('edit_course',course_id=course_id))
    c.close()
    return page('''<section class="card"><h2>Editar curso</h2><p>As alterações na grade afetam as turmas ligadas a este curso. Chamadas e notas existentes são preservadas; uma disciplina com histórico não pode ser removida ou renomeada.</p><form method="post" id="edit-course-form"><p><label>Nome do curso <input name="name" value="{{course.name}}" maxlength="120" required></label></p><h3>Disciplinas e aulas</h3><div id="subject-rows">{% for subject in subjects %}<div class="subject-row"><input name="subject_name" value="{{subject.name}}" maxlength="100" required><input name="lesson_count" type="number" min="1" max="500" step="1" value="{{subject.lesson_count}}" required><button type="button" class="remove-subject" onclick="this.parentElement.remove()">Remover</button></div>{% endfor %}</div><button type="button" class="btn secondary" onclick="addSubject()">+ Adicionar disciplina</button><p><button type="submit">Salvar alterações</button> <a class="btn" href="/cursos">Cancelar</a></p></form><p class="muted">Se houver chamadas, não diminua uma disciplina abaixo da maior aula já registrada. Para expandir o conteúdo, aumente a quantidade de aulas ou inclua uma nova disciplina.</p></section><script>function addSubject(){let row=document.createElement('div');row.className='subject-row';row.innerHTML='<input name="subject_name" placeholder="Nome da disciplina" maxlength="100" required><input name="lesson_count" type="number" min="1" max="500" step="1" placeholder="Aulas" required><button type="button" class="remove-subject" onclick="this.parentElement.remove()">Remover</button>';document.querySelector('#subject-rows').appendChild(row)}</script>''',course=course,subjects=existing)

@app.route('/turmas',methods=['GET','POST'])
def classes():
    if request.method=='POST':
        name=request.form.get('name','').strip(); course_id=request.form.get('course_id','',type=int); teacher=request.form.get('teacher','').strip()
        c=db(); course=c.execute('SELECT id FROM courses WHERE id=?',(course_id,)).fetchone(); teacher_ok=not teacher or c.execute('SELECT 1 FROM teachers WHERE name=? AND active=1',(teacher,)).fetchone()
        if not name or not course or not teacher_ok: c.close(); flash('Informe o nome da turma, selecione o curso e escolha um professor cadastrado.'); return redirect(url_for('classes'))
        c.execute('INSERT INTO classes(name,schedule,teacher,course_id) VALUES(?,?,?,?)',(name,request.form.get('schedule',''),teacher,course_id)); cid=c.execute('SELECT last_insert_rowid()').fetchone()[0]; c.commit(); c.close(); audit('criou_turma','turma',cid,{'nome':name,'course_id':course_id,'professor':teacher}); flash('Turma cadastrada.')
    q=request.args.get('q','').strip(); c=db(); rows=c.execute('SELECT cl.*,co.name course_name FROM classes cl LEFT JOIN courses co ON co.id=cl.course_id WHERE cl.name LIKE ? ORDER BY cl.name',('%'+q+'%',)).fetchall(); course_options=c.execute('SELECT id,name FROM courses ORDER BY name').fetchall(); teacher_options=c.execute('SELECT name FROM teachers WHERE active=1 ORDER BY name').fetchall(); c.close()
    return page('''<section class="card"><h2>Turmas</h2><form method="post"><input name="name" placeholder="Nome da turma" required><select name="course_id" required><option value="">Selecione o curso</option>{% for course in course_options %}<option value="{{course.id}}">{{course.name}}</option>{% endfor %}</select><input name="schedule" placeholder="Horário"><select name="teacher"><option value="">Selecione o professor (opcional)</option>{% for teacher in teacher_options %}<option value="{{teacher.name}}">{{teacher.name}}</option>{% endfor %}</select><button>Salvar turma</button></form><p class="muted">A turma usa a grade curricular do curso selecionado.</p><a class="btn" href="/cursos">Gerenciar cursos e grades</a> · <a href="/professores">Cadastrar professores</a></section><section class="card"><form method="get"><input name="q" value="{{q}}" placeholder="Buscar turma"><button>Buscar</button> <a href="/turmas">Limpar</a></form><div class="scroll"><table><tr><th>Turma</th><th>Curso</th><th>Horário</th><th>Professor</th><th></th></tr>{% for x in rows %}<tr><td>{{x.name}}</td><td>{{x.course_name or '—'}}</td><td>{{x.schedule}}</td><td>{{x.teacher}}</td><td><a href="/turmas/{{x.id}}">Alunos / matrículas</a> · <a href="/turmas/{{x.id}}/editar">Editar</a></td></tr>{% else %}<tr><td colspan="5">Nenhuma turma encontrada.</td></tr>{% endfor %}</table></div></section>''',rows=rows,q=q,course_options=course_options,teacher_options=teacher_options)

@app.route('/professores',methods=['GET','POST'])
def teachers_page():
    if request.method=='POST':
        name=request.form.get('name','').strip(); phone=request.form.get('phone','').strip()
        if not name or len(name)>120 or len(phone)>40:
            flash('Informe o nome do professor e confira o tamanho do telefone.')
        else:
            c=db()
            try:
                c.execute('INSERT INTO teachers(name,phone) VALUES(?,?)',(name,phone)); tid=c.execute('SELECT last_insert_rowid()').fetchone()[0]; c.commit(); c.close(); audit('cadastrou_professor','professor',tid,{'nome':name}); flash('Professor cadastrado.')
            except sqlite3.IntegrityError:
                c.close(); flash('Já existe um professor com esse nome.')
        return redirect(url_for('teachers_page'))
    c=db(); teachers=c.execute('SELECT * FROM teachers ORDER BY active DESC,name').fetchall(); counts={t['name']:c.execute('SELECT COUNT(*) FROM classes WHERE teacher=?',(t['name'],)).fetchone()[0] for t in teachers}; c.close()
    return page('''<section class="card"><h2>Professores</h2><p>Cadastre a equipe docente para selecionar o professor ao criar uma turma. O cadastro do professor é separado da conta de acesso ao sistema.</p><form method="post"><input name="name" maxlength="120" placeholder="Nome do professor" required><input name="phone" maxlength="40" placeholder="Telefone (opcional)"><button>Cadastrar professor</button></form><p class="muted">Para criar uma senha e permitir que alguém entre no sistema, use a área <a href="/usuarios">Usuários</a>.</p></section><section class="card"><h3>Professores cadastrados</h3><table><tr><th>Nome</th><th>Telefone</th><th>Turmas atribuídas</th></tr>{% for t in teachers %}<tr><td>{{t.name}}</td><td>{{t.phone or '—'}}</td><td>{{counts.get(t.name,0)}}</td></tr>{% else %}<tr><td colspan="3">Nenhum professor cadastrado.</td></tr>{% endfor %}</table></section>''',teachers=teachers,counts=counts)

@app.route('/alunos',methods=['GET','POST'])
def students():
    c=db()
    if request.method=='POST':
        c.execute('INSERT INTO students(name,phone) VALUES(?,?)',(request.form['name'],request.form.get('phone',''))); sid=c.execute('SELECT last_insert_rowid()').fetchone()[0]
        try:
            photo=save_student_photo(request.files.get('photo'),sid)
            if photo: c.execute('UPDATE students SET photo_filename=? WHERE id=?',(photo,sid))
            c.commit(); audit('criou_aluno','aluno',sid,{'nome':request.form['name']}); flash('Aluno cadastrado.' if not photo else 'Aluno cadastrado com foto.')
        except ValueError as err:
            c.rollback(); c.execute('DELETE FROM students WHERE id=?',(sid,)); c.commit(); flash(str(err))
    q=request.args.get('q','').strip(); class_id=request.args.get('class_id','')
    sql='SELECT DISTINCT s.* FROM students s LEFT JOIN enrollments e ON e.student_id=s.id WHERE s.name LIKE ?'; args=['%'+q+'%']
    if class_id: sql+=' AND e.class_id=?'; args.append(class_id)
    sql+=' ORDER BY s.name'; rows=c.execute(sql,args).fetchall(); cls=c.execute('SELECT * FROM classes ORDER BY name').fetchall(); c.close()
    certificates={}
    for student in rows:
        c=db(); enrollments=c.execute('SELECT e.id,cl.name class_name FROM enrollments e JOIN classes cl ON cl.id=e.class_id WHERE e.student_id=? ORDER BY e.start_date DESC,e.id DESC',(student['id'],)).fetchall(); c.close()
        certificates[student['id']]=[]
        for enrollment in enrollments:
            check=certificate_eligibility(enrollment['id'])
            if check:
                certificates[student['id']].append(dict(enrollment_id=enrollment['id'],class_name=enrollment['class_name'],eligible=check['eligible'],reason=check['reason']))
    return page('''<section class="card"><h2>Alunos</h2><form method="post" enctype="multipart/form-data"><input name="name" placeholder="Nome completo" required><input name="phone" placeholder="Telefone (opcional)"><label class="photo-input">Foto pequena (opcional) <input name="photo" type="file" accept="image/jpeg,image/png"></label><button>Cadastrar aluno</button></form><p class="muted">JPG ou PNG, até 3 MB. Você também pode incluir a foto depois em Editar.</p></section><section class="card"><form method="get"><input name="q" value="{{q}}" placeholder="Buscar pelo nome"><select name="class_id"><option value="">Todas as turmas</option>{% for c in cls %}<option value="{{c.id}}" {% if class_id|string==c.id|string %}selected{% endif %}>{{c.name}}</option>{% endfor %}</select><button>Buscar</button> <a href="/alunos">Limpar</a></form><table><tr><th>Foto</th><th>Nome</th><th>Telefone</th><th>Histórico</th><th>Certificado</th></tr>{% for x in rows %}<tr><td>{% if x.photo_filename %}<img class="student-thumb" src="/foto/{{x.id}}" alt="Foto de {{x.name}}">{% else %}<span class="student-thumb initials">{{x.name[:1]}}</span>{% endif %}</td><td>{{x.name}}</td><td>{{x.phone}}</td><td><a href="/aluno/{{x.id}}">Abrir</a> · <a href="/aluno/{{x.id}}/editar">Editar</a></td><td>{% for cert in certificates.get(x.id,[]) %}{% if cert.eligible %}<a class="btn" href="/matricula/{{cert.enrollment_id}}/certificado">Emitir certificado</a>{% else %}<button class="btn" type="button" disabled style="opacity:.52;cursor:not-allowed" title="{{cert.reason}}">Emitir certificado</button><small>{{cert.class_name}} · {{cert.reason}}</small>{% endif %}<br>{% else %}<button class="btn" type="button" disabled style="opacity:.52;cursor:not-allowed" title="O aluno precisa estar matriculado em um curso.">Emitir certificado</button><small>Sem matrícula em curso.</small>{% endfor %}</td></tr>{% else %}<tr><td colspan="5">Nenhum aluno encontrado.</td></tr>{% endfor %}</table></section>''',rows=rows,q=q,cls=cls,class_id=class_id,certificates=certificates)

@app.get('/foto/<int:sid>')
def student_photo(sid):
    c=db(); row=c.execute('SELECT photo_filename FROM students WHERE id=?',(sid,)).fetchone(); c.close()
    if not row or not row['photo_filename']: return '',404
    filename=row['photo_filename']
    if not re.fullmatch(r'aluno_%d\.(jpg|jpeg|png)' % sid,filename): return '',404
    return send_from_directory(PHOTO_DIR,filename,as_attachment=False)

@app.route('/aluno/<int:sid>/editar',methods=['GET','POST'])
def edit_student(sid):
    c=db(); s=c.execute('SELECT * FROM students WHERE id=?',(sid,)).fetchone()
    if not s: c.close(); return 'Aluno não encontrado',404
    if request.method=='POST':
        try:
            photo=save_student_photo(request.files.get('photo'),sid)
            c.execute('UPDATE students SET name=?,phone=?,notes=? WHERE id=?',(request.form['name'].strip(),request.form.get('phone','').strip(),request.form.get('notes','').strip(),sid))
            if photo: c.execute('UPDATE students SET photo_filename=? WHERE id=?',(photo,sid))
            c.commit(); c.close(); audit('editou_aluno','aluno',sid,{'campos':['nome','telefone','observacoes','foto'] if photo else ['nome','telefone','observacoes']}); flash('Cadastro do aluno atualizado.'); return redirect(url_for('student_history',sid=sid))
        except ValueError as err:
            flash(str(err))
    c.close(); return page('''<section class="card"><h2>Editar aluno</h2>{% if s.photo_filename %}<p><img class="student-thumb" src="/foto/{{s.id}}" alt="Foto de {{s.name}}"></p>{% endif %}<form method="post" enctype="multipart/form-data"><p><input name="name" value="{{s.name}}" placeholder="Nome completo" required></p><p><input name="phone" value="{{s.phone}}" placeholder="Telefone"></p><p><label>Foto pequena (opcional) <input name="photo" type="file" accept="image/jpeg,image/png"></label></p><p><textarea name="notes" placeholder="Observações" rows="3">{{s.notes}}</textarea></p><button>Salvar alterações</button> <a class="btn" href="/aluno/{{s.id}}">Cancelar</a></form><p class="muted">JPG ou PNG, até 3 MB. Ao enviar uma nova foto, ela substitui a atual.</p></section>''',s=s)

@app.route('/turmas/<int:cid>',methods=['GET','POST'])
def class_detail(cid):
    c=db(); cl=c.execute('SELECT * FROM classes WHERE id=?',(cid,)).fetchone()
    if not cl: c.close(); return 'Turma não encontrada',404
    modules=modules_for_course(cl['course_id']) if cl['course_id'] else list(MODULES)
    course_name=c.execute('SELECT name FROM courses WHERE id=?',(cl['course_id'],)).fetchone()
    course_name=course_name['name'] if course_name else DEFAULT_COURSE_NAME
    if request.method=='POST':
        sid=int(request.form['student_id']); start=request.form['start_date']; module=request.form['entry_module']
        if module not in dict(modules) or not start or start>date.today().isoformat():
            c.close(); flash('Confira a data e o módulo de entrada.'); return redirect(url_for('class_detail',cid=cid))
        existing=c.execute('SELECT id FROM enrollments WHERE student_id=? AND class_id=?',(sid,cid)).fetchone()
        if existing:
            eid=existing['id']; c.execute('INSERT INTO enrollment_status_history(enrollment_id,status,effective_date,note,changed_by) VALUES(? ,\'ativa\',?,\'Matrícula reativada\',?)',(eid,start,g.current_user['id']))
            c.execute("UPDATE enrollments SET status='ativa',status_changed_at=?,status_note='Matrícula reativada' WHERE id=?",(start,eid))
            message='Matrícula reativada. O histórico anterior foi preservado.'
        else:
            c.execute('INSERT INTO enrollments(student_id,class_id,start_date,entry_module,status,status_changed_at) VALUES(?,?,?,? ,\'ativa\',?)',(sid,cid,start,module,start)); eid=c.execute('SELECT last_insert_rowid()').fetchone()[0]
            c.execute("INSERT INTO enrollment_status_history(enrollment_id,status,effective_date,note,changed_by) VALUES(?,'ativa',?,'Matrícula inicial',?)",(eid,start,g.current_user['id']))
            message='Matrícula realizada.'
        c.commit(); c.close(); audit('criou_ou_reativou_matricula','matricula',eid,{'student_id':sid,'class_id':cid,'data':start,'modulo_entrada':module}); flash(message); return redirect(url_for('class_detail',cid=cid))
    students=c.execute('SELECT * FROM students WHERE id NOT IN (SELECT student_id FROM enrollments WHERE class_id=? AND status=\'ativa\') ORDER BY name',(cid,)).fetchall()
    roster=[dict(r) for r in c.execute('SELECT s.id,s.name,e.id enrollment_id,e.start_date,e.entry_module,e.status,e.status_note FROM enrollments e JOIN students s ON s.id=e.student_id WHERE e.class_id=? ORDER BY CASE e.status WHEN \'ativa\' THEN 0 ELSE 1 END,s.name',(cid,)).fetchall()]; c.close()
    for student in roster:
        done,target,course_pct=course_completion(student['enrollment_id'],student['id'],cid,student['start_date'])
        student.update(done=done,target=target,course_pct=course_pct)
    return page('''<section class="card"><h2>{{cl.name}}</h2><p>{{course_name}} · {{cl.schedule}} · Professor: {{cl.teacher}}</p><a class="btn" href="/exportar/lista-frequencia?class_id={{cl.id}}">Baixar lista de frequência PDF</a><h3>Matricular aluno</h3><form method="post"><select name="student_id" required><option value="">Selecione aluno</option>{% for s in students %}<option value="{{s.id}}">{{s.name}}</option>{% endfor %}</select><input type="date" name="start_date" value="{{today}}" max="{{today}}" required><label>Módulo em que iniciou a matrícula <select name="entry_module" required>{% for n,q in modules %}<option value="{{n}}">{{n}}</option>{% endfor %}</select></label><button>Matricular / reativar</button></form><p class="muted">A frequência começa na matrícula; o módulo de início fica registrado para consulta. O progresso acompanha as {{total_lessons}} aulas do curso, em qualquer ordem.</p></section><section class="card"><h2>Alunos da turma</h2><div class="scroll"><table><tr><th>Aluno</th><th>Matrícula</th><th>Módulo em que iniciou</th><th>Situação</th><th>Progresso do curso</th><th>Histórico / notas</th><th></th></tr>{% for s in roster %}<tr><td>{{s.name}}</td><td>{{s.start_date}}</td><td>{{s.entry_module}}</td><td>{{labels.get(s.status,s.status)}}</td><td><div class="course-progress" aria-label="{{s.course_pct}} por cento do percurso concluído"><div class="course-progress-label"><span>{{s.course_pct}}%</span><small>{{s.done}} / {{s.target}} aulas</small></div><div class="course-progress-track"><div class="course-progress-fill" style="width:{{s.course_pct}}%"></div></div></div></td><td><a href="/aluno/{{s.id}}">Abrir</a></td><td><a href="/matricula/{{s.enrollment_id}}/situacao">Alterar situação</a></td></tr>{% else %}<tr><td colspan="7">Ainda não há matrículas.</td></tr>{% endfor %}</table></div><p class="muted">O progresso usa a grade deste curso e não substitui a frequência nem a situação de aprovação.</p></section>''',cl=cl,students=students,roster=roster,today=date.today().isoformat(),modules=modules,total_lessons=sum(q for _,q in modules),course_name=course_name,labels=ENROLLMENT_STATUSES)

@app.route('/turmas/<int:cid>/editar',methods=['GET','POST'])
def edit_class(cid):
    c=db(); cl=c.execute('SELECT * FROM classes WHERE id=?',(cid,)).fetchone()
    if not cl: c.close(); return 'Turma não encontrada',404
    if request.method=='POST':
        teacher=request.form.get('teacher','').strip()
        if teacher and not c.execute('SELECT 1 FROM teachers WHERE name=? AND active=1',(teacher,)).fetchone(): c.close(); flash('Selecione um professor cadastrado.'); return redirect(url_for('edit_class',cid=cid))
        c.execute('UPDATE classes SET name=?,schedule=?,teacher=? WHERE id=?',(request.form['name'].strip(),request.form.get('schedule','').strip(),teacher,cid)); c.commit(); c.close(); audit('editou_turma','turma',cid,{'campos':['nome','horario','professor']}); flash('Dados da turma atualizados.'); return redirect(url_for('class_detail',cid=cid))
    teacher_options=c.execute('SELECT name FROM teachers WHERE active=1 ORDER BY name').fetchall(); c.close(); return page('''<section class="card"><h2>Editar turma</h2><form method="post"><p><input name="name" value="{{cl.name}}" required></p><p><input name="schedule" value="{{cl.schedule}}" placeholder="Horário"></p><p><select name="teacher"><option value="">Sem professor atribuído</option>{% for teacher in teacher_options %}<option value="{{teacher.name}}" {% if cl.teacher==teacher.name %}selected{% endif %}>{{teacher.name}}</option>{% endfor %}</select> · <a href="/professores">Cadastrar professor</a></p><button>Salvar alterações</button> <a class="btn" href="/turmas/{{cl.id}}">Cancelar</a></form></section>''',cl=cl,teacher_options=teacher_options)

@app.route('/chamadas')
def calls():
    c=db(); cls=c.execute('SELECT * FROM classes ORDER BY name').fetchall(); q=request.args.get('q','').strip(); class_id=request.args.get('class_id',''); module=request.args.get('module',''); start=request.args.get('start',''); end=request.args.get('end','')
    sql='SELECT m.*,cl.name class_name FROM meetings m JOIN classes cl ON cl.id=m.class_id WHERE cl.name LIKE ?'; args=['%'+q+'%']
    if class_id: sql+=' AND m.class_id=?'; args.append(class_id)
    if module: sql+=' AND m.module=?'; args.append(module)
    if start: sql+=' AND m.meeting_date>=?'; args.append(start)
    if end: sql+=' AND m.meeting_date<=?'; args.append(end)
    status_filter=request.args.get('status','')
    if status_filter in ('prevista','realizada','cancelada'): sql+=' AND m.status=?'; args.append(status_filter)
    sql+=' ORDER BY meeting_date DESC,m.id DESC'; rows=c.execute(sql,args).fetchall(); modules=[r[0] for r in c.execute('SELECT DISTINCT module FROM meetings ORDER BY module').fetchall()]; c.close()
    return page('''<section class="card"><h2>Chamadas e aulas</h2><a class="btn" href="/chamadas/nova">Planejar aula / nova chamada</a><form method="get"><input name="q" value="{{q}}" placeholder="Buscar turma"><select name="class_id"><option value="">Todas as turmas</option>{% for c in cls %}<option value="{{c.id}}" {% if class_id|string==c.id|string %}selected{% endif %}>{{c.name}}</option>{% endfor %}</select><select name="module"><option value="">Todos os módulos</option>{% for n in modules %}<option {% if module==n %}selected{% endif %}>{{n}}</option>{% endfor %}</select><select name="status"><option value="">Todas as situações</option><option value="prevista" {% if status_filter=='prevista' %}selected{% endif %}>Prevista</option><option value="realizada" {% if status_filter=='realizada' %}selected{% endif %}>Realizada</option><option value="cancelada" {% if status_filter=='cancelada' %}selected{% endif %}>Cancelada</option></select>De <input type="date" name="start" value="{{start}}"> até <input type="date" name="end" value="{{end}}"><button>Filtrar</button> <a href="/chamadas">Limpar</a></form><div class="scroll"><table><tr><th>Data</th><th>Turma</th><th>Módulo</th><th>Aula</th><th>Situação</th><th></th></tr>{% for m in rows %}<tr><td>{{m.meeting_date}}</td><td>{{m.class_name}}</td><td>{{m.module}}</td><td>{{m.lesson}}</td><td>{{labels.get(m.status,m.status)}}{% if m.status=='prevista' and m.meeting_date<today %} · Atrasada{% endif %}</td><td><a href="/chamada/{{m.id}}">{% if m.status=='prevista' %}Fazer chamada{% else %}Abrir / editar{% endif %}</a></td></tr>{% else %}<tr><td colspan="6">Nenhuma aula encontrada.</td></tr>{% endfor %}</table></div></section>''',rows=rows,cls=cls,q=q,class_id=class_id,module=module,start=start,end=end,modules=modules,status_filter=status_filter,labels={'prevista':'Prevista','realizada':'Realizada','cancelada':'Cancelada'},today=date.today().isoformat())

@app.route('/chamadas/nova',methods=['GET','POST'])
def new_call():
    c=db(); cls=c.execute('SELECT * FROM classes ORDER BY name').fetchall()
    curricula={str(cl['id']):modules_for_course(cl['course_id']) if cl['course_id'] else list(MODULES) for cl in cls}
    selected_class=request.args.get('class_id','')
    if selected_class not in curricula:
        selected_class=str(cls[0]['id']) if cls else ''
    default_modules=curricula.get(selected_class,[])
    selected_module=''
    lesson_options=range(1,max((count for _,count in default_modules),default=0)+1)
    selected_lesson=0
    if request.method=='POST':
        try:
            class_id=int(request.form['class_id']); module=request.form['module']; lesson=int(request.form['lesson']); status=request.form.get('status','realizada'); allowed=dict(modules_for_class(class_id))
            if status not in ('prevista','realizada') or lesson<1 or lesson>allowed.get(module,0): raise ValueError
            c.execute('INSERT INTO meetings(class_id,meeting_date,module,lesson,status,created_by) VALUES(?,?,?,?,?,?)',(class_id,request.form['meeting_date'],module,lesson,status,g.current_user['id'])); mid=c.execute('SELECT last_insert_rowid()').fetchone()[0]; c.commit(); c.close(); audit('criou_aula_'+status,'aula',mid,{'data':request.form['meeting_date'],'modulo':module,'aula':lesson}); return redirect(url_for('take_call',mid=mid) if status=='realizada' else url_for('calls'))
        except ValueError:
            c.close(); flash('Confira o módulo, a aula e a situação.'); return redirect(url_for('new_call'))
        except sqlite3.IntegrityError:
            m=c.execute('SELECT id FROM meetings WHERE class_id=? AND meeting_date=? AND module=? AND lesson=?',(request.form['class_id'],request.form['meeting_date'],request.form['module'],request.form['lesson'])).fetchone(); c.close(); flash('Esta aula já tem chamada cadastrada. Você pode abri-la e corrigir os registros.'); return redirect(url_for('take_call',mid=m['id']))
    c.close(); return page('''<section class="card"><h2>Planejar aula ou iniciar chamada</h2><form method="post"><p><label>Turma <select name="class_id" id="class_id" required onchange="setModules()"><option value="">Selecione a turma</option>{% for c in cls %}<option value="{{c.id}}" {% if c.id|string==selected_class %}selected{% endif %}>{{c.name}}</option>{% endfor %}</select></label><label>Data <input name="meeting_date" type="date" value="{{today}}" required></label></p><fieldset class="module-picker"><legend>Escolha a matéria da chamada</legend><div class="module-choices" id="module-options">{% for name,count in default_modules %}<label class="module-choice"><input type="radio" name="module" value="{{name}}" data-q="{{count}}" required onchange="setLessons()"><span>{{name}}</span><small>{{count}} aula(s)</small></label>{% else %}<p class="muted">Esta turma ainda não tem disciplinas cadastradas no curso.</p>{% endfor %}</div></fieldset><p class="call-fields"><label>Aula <select name="lesson" id="lesson" required><option value="" selected>Escolha a matéria primeiro</option>{% for n in lesson_options %}<option value="{{n}}">Aula {{n}}</option>{% endfor %}</select></label><label>Situação <select name="status"><option value="realizada">Realizada (fazer chamada agora)</option><option value="prevista">Prevista (somente planejar)</option></select></label><button>Continuar</button></p></form></section><script>const curricula={{curricula|tojson}};function setModules(){const s=document.querySelector('#class_id'),box=document.querySelector('#module-options');box.innerHTML='';for(const [name,count] of (curricula[s.value]||[])){const label=document.createElement('label');label.className='module-choice';const radio=document.createElement('input');radio.type='radio';radio.name='module';radio.value=name;radio.dataset.q=count;radio.required=true;radio.onchange=setLessons;const title=document.createElement('span');title.textContent=name;const detail=document.createElement('small');detail.textContent=count+' aula(s)';label.append(radio,title,detail);box.appendChild(label)}setLessons()}function setLessons(){const picked=document.querySelector('input[name="module"]:checked'),l=document.querySelector('#lesson');l.innerHTML='';l.add(new Option(picked?'Escolha a aula':'Escolha a matéria primeiro',''));const q=+(picked?.dataset.q||0);for(let i=1;i<=q;i++)l.add(new Option('Aula '+i,i))}setLessons()</script>''',cls=cls,today=date.today().isoformat(),curricula=curricula,selected_class=selected_class,default_modules=default_modules,selected_module=selected_module,lesson_options=lesson_options,selected_lesson=selected_lesson)

@app.route('/chamada/<int:mid>',methods=['GET','POST'])
def take_call(mid):
    c=db(); m=c.execute('SELECT m.*,cl.name class_name FROM meetings m JOIN classes cl ON cl.id=m.class_id WHERE m.id=?',(mid,)).fetchone()
    if not m: c.close(); return 'Chamada não encontrada',404
    if request.method=='POST':
        changed=[]
        for k,v in request.form.items():
            if k.startswith('s_') and v in ('P','F'):
                sid=int(k[2:]); old=c.execute('SELECT mark FROM attendance WHERE meeting_id=? AND student_id=?',(mid,sid)).fetchone()
                if not old or old['mark']!=v: changed.append({'aluno_id':sid,'de':old['mark'] if old else None,'para':v})
                c.execute('INSERT INTO attendance(meeting_id,student_id,mark) VALUES(?,?,?) ON CONFLICT(meeting_id,student_id) DO UPDATE SET mark=excluded.mark',(mid,sid,v))
            elif k.startswith('s_') and v=='X':
                sid=int(k[2:]); old=c.execute('SELECT mark FROM attendance WHERE meeting_id=? AND student_id=?',(mid,sid)).fetchone()
                if old: changed.append({'aluno_id':sid,'de':old['mark'],'para':None})
                c.execute('DELETE FROM attendance WHERE meeting_id=? AND student_id=?',(mid,sid))
        c.execute("UPDATE meetings SET status='realizada',updated_by=? WHERE id=?",(g.current_user['id'],mid)); c.commit(); c.close()
        audit('salvou_chamada','aula',mid,{'alteracoes':changed}); flash('Chamada salva.'); return redirect(url_for('calls'))
    if m['status']=='cancelada':
        c.close(); return page('''<section class="card"><h2>Aula cancelada: {{m.class_name}}</h2><p>{{m.meeting_date}} · {{m.module}} · Aula {{m.lesson}}</p><p>Esta aula está cancelada e não entra no cálculo de frequência.</p><a class="btn" href="/chamada/{{m.id}}/editar">Alterar situação da aula</a> <a class="btn" href="/chamadas">Voltar às chamadas</a></section>''',m=m)
    roster=c.execute('''SELECT s.id,s.name,a.mark FROM enrollments e JOIN students s ON s.id=e.student_id
        LEFT JOIN attendance a ON a.student_id=s.id AND a.meeting_id=?
        WHERE e.class_id=? AND e.start_date<=?
        AND (SELECT h.status FROM enrollment_status_history h WHERE h.enrollment_id=e.id AND h.effective_date<=? ORDER BY h.effective_date DESC,h.id DESC LIMIT 1)='ativa'
        ORDER BY s.name''',(mid,m['class_id'],m['meeting_date'],m['meeting_date'])).fetchall(); c.close()
    return page('''<section class="card"><h2>Chamada: {{m.class_name}}</h2><p>{{m.meeting_date}} · {{m.module}} · Aula {{m.lesson}} <span class="pill">{{labels.get(m.status,m.status)}}</span> · <a href="/chamada/{{m.id}}/editar">Editar aula / situação</a></p><form method="post"><div class="scroll"><table><tr><th>Aluno</th><th>Registro</th></tr>{% for s in roster %}<tr><td>{{s.name}}</td><td><label><input type="radio" name="s_{{s.id}}" value="P" {% if s.mark=='P' %}checked{% endif %}> Presente</label><label><input type="radio" name="s_{{s.id}}" value="F" {% if s.mark=='F' %}checked{% endif %}> Falta</label><label><input type="radio" name="s_{{s.id}}" value="X"> Limpar</label></td></tr>{% else %}<tr><td colspan="2">Não há alunos ativos matriculados nesta data.</td></tr>{% endfor %}</table></div><button>Salvar chamada</button> <a class="btn" href="/chamadas">Voltar</a></form><p class="muted">Use “Limpar” para remover um registro lançado por engano.</p></section>''',m=m,roster=roster,labels={'prevista':'Prevista','realizada':'Realizada','cancelada':'Cancelada'})

@app.route('/chamada/<int:mid>/editar',methods=['GET','POST'])
def edit_meeting(mid):
    c=db(); m=c.execute('SELECT * FROM meetings WHERE id=?',(mid,)).fetchone()
    if not m: c.close(); return 'Aula não encontrada',404
    modules=modules_for_class(m['class_id'])
    if request.method=='POST':
        module=request.form['module']; lesson=int(request.form['lesson']); allowed=dict(modules).get(module,0)
        status=request.form.get('status','realizada'); note=request.form.get('status_note','').strip()
        if not allowed or lesson<1 or lesson>allowed or status not in ('prevista','realizada','cancelada'): c.close(); flash('Módulo, aula ou situação inválida.'); return redirect(url_for('edit_meeting',mid=mid))
        try:
            c.execute('UPDATE meetings SET meeting_date=?,module=?,lesson=?,status=?,status_note=?,updated_by=? WHERE id=?',(request.form['meeting_date'],module,lesson,status,note,g.current_user['id'],mid)); c.commit()
        except sqlite3.IntegrityError: c.close(); flash('Já existe uma chamada igual para esta turma, data, módulo e aula.'); return redirect(url_for('edit_meeting',mid=mid))
        c.close(); audit('editou_aula','aula',mid,{'data':request.form['meeting_date'],'modulo':module,'aula':lesson,'situacao':status,'observacao':note}); flash('Dados da aula atualizados.'); return redirect(url_for('take_call',mid=mid))
    cls=c.execute('SELECT name FROM classes WHERE id=?',(m['class_id'],)).fetchone(); c.close()
    return page('''<section class="card"><h2>Editar aula e situação</h2><form method="post"><p>Turma: {{class_name}}</p><p><label>Data <input type="date" name="meeting_date" value="{{m.meeting_date}}" required></label></p><p><label>Módulo <select name="module" id="module" onchange="setLessons()">{% for n,q in modules %}<option value="{{n}}" data-q="{{q}}" {% if m.module==n %}selected{% endif %}>{{n}}</option>{% endfor %}</select></label> <label>Aula <select name="lesson" id="lesson" data-current="{{m.lesson}}"></select></label></p><p><label>Situação <select name="status"><option value="prevista" {% if m.status=='prevista' %}selected{% endif %}>Prevista</option><option value="realizada" {% if m.status=='realizada' %}selected{% endif %}>Realizada</option><option value="cancelada" {% if m.status=='cancelada' %}selected{% endif %}>Cancelada</option></select></label></p><p><textarea name="status_note" rows="2" placeholder="Observação (opcional)">{{m.status_note}}</textarea></p><button>Salvar alterações</button> <a class="btn" href="/chamada/{{m.id}}">Voltar</a></form><p class="muted">Aulas previstas e canceladas ficam fora dos cálculos de frequência. A chamada preenchida é preservada se mudar a situação.</p></section><script>function setLessons(){let s=document.querySelector('#module'),q=+s.options[s.selectedIndex].dataset.q,l=document.querySelector('#lesson'),cur=+l.dataset.current;l.innerHTML='';for(let i=1;i<=q;i++)l.add(new Option('Aula '+i,i,i===cur,i===cur))}setLessons()</script>''',m=m,class_name=cls['name'],modules=modules)

@app.route('/matricula/<int:eid>/notas',methods=['GET','POST'])
def enrollment_grades(eid):
    c=db(); enrollment=c.execute('''SELECT e.*,s.name student,cl.name class_name,cl.course_id FROM enrollments e JOIN students s ON s.id=e.student_id JOIN classes cl ON cl.id=e.class_id WHERE e.id=?''',(eid,)).fetchone()
    if not enrollment: c.close(); return 'Matrícula não encontrada',404
    modules=modules_for_course(enrollment['course_id']) if enrollment['course_id'] else list(MODULES)
    completion={m['name']:m['complete'] for m in module_summary(eid,enrollment['student_id'],enrollment['class_id'],enrollment['start_date'])}
    if request.method=='POST':
        changed=[]; today=date.today().isoformat()
        try:
            for idx,(module,count) in enumerate(modules):
                score_text=request.form.get(f'score_{idx}','').strip(); grade_date=request.form.get(f'date_{idx}',today); note=request.form.get(f'note_{idx}','').strip()
                old=c.execute('SELECT score FROM module_grades WHERE enrollment_id=? AND module=?',(eid,module)).fetchone()
                if request.form.get(f'clear_{idx}')=='1':
                    if old: c.execute('DELETE FROM module_grades WHERE enrollment_id=? AND module=?',(eid,module)); changed.append(module)
                    continue
                if not score_text:
                    if old and (request.form.get(f'date_{idx}') or request.form.get(f'note_{idx}') is not None):
                        if not completion.get(module,False): raise ValueError(f'Conclua {module} antes de lançar a nota.')
                        if not grade_date or grade_date<enrollment['start_date'] or grade_date>today: raise ValueError(f'Confira a data da nota de {module}.')
                        c.execute('UPDATE module_grades SET graded_at=?,note=?,updated_by=?,updated_at=CURRENT_TIMESTAMP WHERE enrollment_id=? AND module=?',(grade_date,note,g.current_user['id'],eid,module)); changed.append(module)
                    continue
                if not completion.get(module,False): raise ValueError(f'Conclua todas as aulas de {module} antes de lançar a nota.')
                score=Decimal(score_text)
                if score<0 or score>10 or not grade_date or grade_date<enrollment['start_date'] or grade_date>today: raise ValueError(f'Confira a nota (0 a 10) e a data de {module}.')
                c.execute('''INSERT INTO module_grades(enrollment_id,module,score,note,graded_at,updated_by) VALUES(?,?,?,?,?,?)
                    ON CONFLICT(enrollment_id,module) DO UPDATE SET score=excluded.score,note=excluded.note,graded_at=excluded.graded_at,updated_by=excluded.updated_by,updated_at=CURRENT_TIMESTAMP''',(eid,module,float(score),note,grade_date,g.current_user['id'])); changed.append(module)
            c.commit(); c.close(); audit('lancou_notas','matricula',eid,{'disciplinas':changed}); flash('Notas salvas. A média mínima por matéria é 7; a aprovação geral continua calculada separadamente pela frequência.'); return redirect(url_for('enrollment_grades',eid=eid))
        except (ValueError,InvalidOperation):
            c.rollback(); c.close(); flash('Não foi possível salvar. Confira conclusão da matéria, nota entre 0 e 10 e data.'); return redirect(url_for('enrollment_grades',eid=eid))
    grades={r['module']:dict(r) for r in c.execute('SELECT module,score,note,graded_at FROM module_grades WHERE enrollment_id=?',(eid,)).fetchall()}; c.close()
    return page('''<section class="card"><h2>Notas por matéria</h2><p><b>{{e.student}}</b> · {{e.class_name}} · Matrícula desde {{e.start_date}}</p><p>A nota final de cada matéria é de 0 a 10. A média mínima é <b>7</b>. O lançamento fica disponível quando todas as aulas da matéria estiverem concluídas. A nota da matéria não altera a aprovação geral por frequência.</p><form method="post"><div class="scroll"><table><tr><th>Matéria</th><th>Aulas</th><th>Conclusão</th><th>Nota</th><th>Data</th><th>Observação</th><th></th></tr>{% for m in modules %}{% set g=grades.get(m[0]) %}<tr><td>{{m[0]}}</td><td>{{m[1]}}</td><td>{% if completion.get(m[0]) %}<span class="ok">Concluída</span>{% else %}<span class="muted">Pendente</span>{% endif %}</td><td><input type="number" name="score_{{loop.index0}}" min="0" max="10" step="0.01" value="{{g.score if g else ''}}" placeholder="0–10" {% if not completion.get(m[0]) and not g %}disabled{% endif %}></td><td><input type="date" name="date_{{loop.index0}}" value="{{g.graded_at if g else today}}" min="{{e.start_date}}" max="{{today}}" {% if not completion.get(m[0]) and not g %}disabled{% endif %}></td><td><input name="note_{{loop.index0}}" value="{{g.note if g else ''}}" maxlength="300" placeholder="Opcional" {% if not completion.get(m[0]) and not g %}disabled{% endif %}></td><td>{% if g %}<span class="report-pill {{'good' if g.score>=7 else 'bad'}}">{{'Aprovado' if g.score>=7 else 'Abaixo da média'}}</span><br><label><input type="checkbox" name="clear_{{loop.index0}}" value="1"> Remover nota</label>{% endif %}</td></tr>{% endfor %}</table></div><button>Salvar notas</button> <a class="btn" href="/aluno/{{e.student_id}}">Voltar ao histórico</a></form></section>''',e=enrollment,modules=modules,completion=completion,grades=grades,today=date.today().isoformat())

def _certificate_wrap(text,font,size,width):
    from reportlab.pdfbase.pdfmetrics import stringWidth
    lines=[]; current=''
    for word in text.split():
        trial=(current+' '+word).strip()
        if current and stringWidth(trial,font,size)>width:
            lines.append(current); current=word
        else: current=trial
    if current: lines.append(current)
    return lines

@app.get('/matricula/<int:eid>/certificado')
def issue_certificate(eid):
    from reportlab.lib.colors import HexColor, white
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfbase.pdfmetrics import stringWidth

    cert=certificate_eligibility(eid)
    if not cert:
        return 'Matrícula não encontrada',404
    if not cert['eligible']:
        flash('Certificado indisponível: '+cert['reason'])
        return redirect(url_for('student_history',sid=cert['student_id']))

    font_regular='Helvetica'; font_bold='Helvetica-Bold'; font_script='Times-Italic'
    font_paths={'MasterKeySans':r'C:\Windows\Fonts\arial.ttf','MasterKeySansBold':r'C:\Windows\Fonts\arialbd.ttf',
                'MasterKeyScript':r'C:\Windows\Fonts\segoesc.ttf'}
    for name,path in font_paths.items():
        if os.path.isfile(path):
            try: pdfmetrics.registerFont(TTFont(name,path))
            except Exception: pass
    if 'MasterKeySans' in pdfmetrics.getRegisteredFontNames(): font_regular='MasterKeySans'
    if 'MasterKeySansBold' in pdfmetrics.getRegisteredFontNames(): font_bold='MasterKeySansBold'
    if 'MasterKeyScript' in pdfmetrics.getRegisteredFontNames(): font_script='MasterKeyScript'

    page_size=(842.25,595.5); width,height=page_size; buffer=io.BytesIO(); pdf=canvas.Canvas(buffer,pagesize=page_size)
    assets=os.path.join(APP_DIR,'assets')
    front=os.path.join(assets,'certificate_front.png'); back=os.path.join(assets,'certificate_back.png')
    navy=HexColor('#172f78'); gold=HexColor('#b99031'); ink=HexColor('#20283a'); soft=HexColor('#fbfaf7')
    if os.path.isfile(front): pdf.drawImage(ImageReader(front),0,0,width=width,height=height)
    else:
        pdf.setFillColor(soft); pdf.rect(0,0,width,height,fill=1,stroke=0)
        pdf.setStrokeColor(gold); pdf.setLineWidth(3); pdf.rect(18,18,width-36,height-36,fill=0,stroke=1)
        pdf.setFillColor(navy); pdf.setFont(font_bold,29); pdf.drawCentredString(width/2,480,'CERTIFICADO')

    # Replace the sample student's name, course description and issue date.
    pdf.setFillColor(soft); pdf.rect(318,334,472,55,fill=1,stroke=0)
    name_size=23
    while name_size>13 and stringWidth(cert['student'],font_script,name_size)>445: name_size-=1
    pdf.setFillColor(ink); pdf.setFont(font_script,name_size); pdf.drawCentredString(553,351,cert['student'])
    pdf.setFillColor(soft); pdf.rect(306,165,489,165,fill=1,stroke=0)
    body=(f"concluiu com êxito o curso de {cert['course_name']}, oferecido pela MasterKey - Centro de Treinamento e Desenvolvimento Profissional. "
          f"Cumpriu integralmente o percurso curricular, com {cert['pct']}% de frequência e média final {cert['average']:.1f}. "
          "As matérias e respectivas notas constam no histórico escolar no verso deste certificado.")
    pdf.setFillColor(ink); pdf.setFont(font_regular,10.5)
    for i,line in enumerate(_certificate_wrap(body,font_regular,10.5,462)):
        pdf.drawString(315,310-i*15,line)
    months=['janeiro','fevereiro','março','abril','maio','junho','julho','agosto','setembro','outubro','novembro','dezembro']
    today=date.today(); issued=f"Campo Grande, {today.day} de {months[today.month-1]} de {today.year}."
    pdf.setFillColor(soft); pdf.rect(365,146,380,28,fill=1,stroke=0)
    pdf.setFillColor(ink); pdf.setFont(font_regular,10.5); pdf.drawCentredString(554,155,issued)
    pdf.showPage()

    if os.path.isfile(back): pdf.drawImage(ImageReader(back),0,0,width=width,height=height)
    else:
        pdf.setFillColor(white); pdf.rect(0,0,width,height,fill=1,stroke=0)
        pdf.setStrokeColor(gold); pdf.setLineWidth(3); pdf.rect(18,18,width-36,height-36,fill=0,stroke=1)
    # Keep the original gold frame while replacing the sample legal-course curriculum.
    pdf.setFillColor(white); pdf.rect(23,23,width-46,height-46,fill=1,stroke=0)
    pdf.setFillColor(navy); pdf.setFont(font_bold,23); pdf.drawCentredString(width/2,546,'HISTÓRICO ESCOLAR')
    pdf.setFillColor(ink); pdf.setFont(font_bold,10); pdf.drawString(38,519,cert['course_name'][:72])
    pdf.setFont(font_regular,9); pdf.drawString(38,503,'Aluno(a): '+cert['student'][:75])
    pdf.drawRightString(width-38,503,'Data de emissão: '+today.strftime('%d/%m/%Y'))

    subjects=cert['modules']; split=(len(subjects)+1)//2; columns=[subjects[:split],subjects[split:]]
    col_x=[38,431]; col_w=373; top=478; bottom=104
    rows=max(1,max(len(x) for x in columns)); row_h=min(55,(top-bottom-24)/rows)
    for col_index,items in enumerate(columns):
        x=col_x[col_index]
        pdf.setFillColor(navy); pdf.roundRect(x,top-22,col_w,22,4,fill=1,stroke=0)
        pdf.setFillColor(white); pdf.setFont(font_bold,8.5)
        pdf.drawString(x+9,top-15,'MATÉRIA'); pdf.drawCentredString(x+286,top-15,'NOTA'); pdf.drawRightString(x+col_w-10,top-15,'RESULTADO')
        for idx,(subject,count) in enumerate(items):
            y=top-24-(idx+1)*row_h
            if idx%2==0:
                pdf.setFillColor(HexColor('#f1f4f9')); pdf.rect(x,y,col_w,row_h,fill=1,stroke=0)
            grade=cert['grades'][subject.casefold()]['score']
            fs=min(10.5,max(7.2,10.5 if row_h>=22 else row_h*.48))
            label=subject
            while label and stringWidth(label,font_regular,fs)>245: label=label[:-2].rstrip()+'…'
            pdf.setFillColor(ink); pdf.setFont(font_regular,fs); pdf.drawString(x+9,y+(row_h-fs)/2+2,label)
            pdf.setFont(font_bold,fs); pdf.drawCentredString(x+286,y+(row_h-fs)/2+2,f'{grade:.1f}')
            pdf.setFillColor(HexColor('#168256')); pdf.setFont(font_bold,7.4); pdf.drawRightString(x+col_w-10,y+(row_h-7.4)/2+2,'APROVADO')
            pdf.setStrokeColor(HexColor('#d8deea')); pdf.setLineWidth(.35); pdf.line(x,y,x+col_w,y)

    pdf.setStrokeColor(gold); pdf.setLineWidth(1.2); pdf.line(38,79,width-38,79)
    pdf.setFillColor(navy); pdf.setFont(font_bold,10)
    pdf.drawCentredString(width/2,62,f"Média geral: {cert['average']:.1f}   •   Frequência: {cert['pct']}%   •   Resultado final: APROVADO")
    pdf.setFillColor(ink); pdf.setFont(font_regular,8); pdf.drawCentredString(width/2,44,'Critérios atendidos: aulas concluídas, média mínima 7 por matéria e frequência mínima de 70%.')
    pdf.save(); buffer.seek(0)
    audit('emitiu_certificado','matricula',eid,{'aluno':cert['student'],'curso':cert['course_name'],'media':round(cert['average'],2),'frequencia':cert['pct']})
    safe=re.sub(r'[^A-Za-z0-9_-]+','_',cert['student']).strip('_') or 'aluno'
    return send_file(buffer,as_attachment=True,download_name=f'certificado_masterkey_{safe}.pdf',mimetype='application/pdf')

@app.route('/aluno/<int:sid>')
def student_history(sid):
    c=db(); s=c.execute('SELECT * FROM students WHERE id=?',(sid,)).fetchone()
    if not s: c.close(); return 'Aluno não encontrado',404
    enroll=c.execute('SELECT e.*,cl.name class_name FROM enrollments e JOIN classes cl ON cl.id=e.class_id WHERE e.student_id=? ORDER BY e.start_date',(sid,)).fetchall(); history=[]
    for e in enroll:
        total,present,pct,status,done,target,complete,streak=progress(sid,e['class_id'],e['start_date'],e['entry_module'],e['id']); course_done,course_total,course_pct=course_completion(e['id'],sid,e['class_id'],e['start_date']); grades={r['module']:dict(r) for r in c.execute('SELECT module,score,note,graded_at FROM module_grades WHERE enrollment_id=?',(e['id'],)).fetchall()}; history.append(dict(enrollment_id=e['id'],class_name=e['class_name'],start=e['start_date'],entry=e['entry_module'],total=total,present=present,pct=pct,status=status,done=course_done,target=course_total,course_pct=course_pct,complete=complete,alert=alert_for(total,pct,status,streak),modules=module_summary(e['id'],sid,e['class_id'],e['start_date']),grades=grades,certificate=certificate_eligibility(e['id'])))
    meetings=c.execute("SELECT m.meeting_date,m.module,m.lesson,a.mark,cl.name class_name FROM attendance a JOIN meetings m ON m.id=a.meeting_id JOIN classes cl ON cl.id=m.class_id WHERE a.student_id=? AND m.status='realizada' ORDER BY m.meeting_date DESC",(sid,)).fetchall(); c.close()
    return page('''<section class="card"><h2>{{s.name}}</h2><p>{{s.phone}} · <a href="/aluno/{{s.id}}/editar">Editar cadastro</a></p>{% for e in history %}<h3>Progresso do percurso · {{e.class_name}}</h3><div class="course-progress" style="max-width:360px"><div class="course-progress-label"><span>{{e.course_pct}}% concluído</span><small>{{e.done}} / {{e.target}} aulas</small></div><div class="course-progress-track"><div class="course-progress-fill" style="width:{{e.course_pct}}%"></div></div></div><div class="module-grid">{% for m in e.modules %}<div class="module-item {{'done' if m.complete else 'pending'}}"><b>{{m.name}}</b><small>{{m.status}}{% if e.grades.get(m.name) %} · Nota {{'%.2f'|format(e.grades[m.name].score)}} · {{'Aprovado' if e.grades[m.name].score>=7 else 'Abaixo da média'}}{% endif %}</small></div>{% endfor %}</div><p><a class="btn" href="/matricula/{{e.enrollment_id}}/notas">Lançar / editar notas das matérias</a> {% if e.certificate.eligible %}<a class="btn" href="/matricula/{{e.enrollment_id}}/certificado">Emitir certificado em PDF</a>{% else %}<button type="button" disabled style="opacity:.52;cursor:not-allowed" title="{{e.certificate.reason}}">Emitir certificado</button> <small>{{e.certificate.reason}}</small>{% endif %}</p>{% endfor %}<h3>Resumo por turma</h3><div class="scroll"><table><tr><th>Turma</th><th>Matrícula</th><th>Módulo de início</th><th>Presenças</th><th>Frequência</th><th>Progresso</th><th>Situação</th><th>Alerta</th></tr>{% for e in history %}<tr><td>{{e.class_name}}</td><td>{{e.start}}</td><td>{{e.entry}}</td><td>{{e.present}} / {{e.total}}</td><td>{{e.pct}}%</td><td>{{e.course_pct}}% ({{e.done}} / {{e.target}})</td><td>{{e.status}}</td><td class="bad">{{e.alert}}</td></tr>{% else %}<tr><td colspan="8">Sem matrícula.</td></tr>{% endfor %}</table></div><p class="muted">O progresso do conteúdo acompanha as aulas ministradas, mesmo quando o aluno faltou. Faltas continuam no cálculo de frequência e aprovação; aulas de recuperação podem ser registradas em uma nova chamada da mesma matéria e aula.</p></section><section class="card"><h3>Histórico de chamadas</h3><table><tr><th>Data</th><th>Turma</th><th>Módulo</th><th>Aula</th><th>Registro</th></tr>{% for x in meetings %}<tr><td>{{x.meeting_date}}</td><td>{{x.class_name}}</td><td>{{x.module}}</td><td>{{x.lesson}}</td><td>{{'Presente' if x.mark=='P' else 'Falta'}}</td></tr>{% else %}<tr><td colspan="5">Sem registros.</td></tr>{% endfor %}</table></section>''',s=s,history=history,meetings=meetings)

@app.get('/alertas')
def alerts_page():
    c=db(); enrollments=c.execute("SELECT e.id,e.student_id,e.class_id,e.start_date,e.entry_module,s.name student,cl.name class_name FROM enrollments e JOIN students s ON s.id=e.student_id JOIN classes cl ON cl.id=e.class_id WHERE e.status='ativa' ORDER BY s.name").fetchall(); c.close(); rows=[]
    for e in enrollments:
        total,present,pct,status,done,target,complete,streak=progress(e['student_id'],e['class_id'],e['start_date'],e['entry_module'],e['id']); alert=alert_for(total,pct,status,streak)
        if alert: rows.append(dict(id=e['student_id'],student=e['student'],class_name=e['class_name'],alert=alert,pct=pct,present=present,total=total))
    return page('''<section class="card"><h2>Alertas de acompanhamento</h2><p class="muted">O alerta de frequência aparece depois de quatro aulas registradas; duas faltas seguidas são sinalizadas imediatamente.</p><table><tr><th>Aluno</th><th>Turma</th><th>Alerta</th><th>Frequência</th><th></th></tr>{% for r in rows %}<tr><td>{{r.student}}</td><td>{{r.class_name}}</td><td class="bad">{{r.alert}}</td><td>{{r.present}}/{{r.total}} ({{r.pct}}%)</td><td><a href="/aluno/{{r.id}}">Histórico</a></td></tr>{% else %}<tr><td colspan="5">Nenhum alerta no momento.</td></tr>{% endfor %}</table></section>''',rows=rows)

def report_rows(q='',class_id=''):
    c=db(); sql='SELECT e.*,s.name student,cl.name class_name,cl.schedule,cl.teacher FROM enrollments e JOIN students s ON s.id=e.student_id JOIN classes cl ON cl.id=e.class_id WHERE s.name LIKE ?'; args=['%'+q+'%']
    if class_id: sql+=' AND cl.id=?'; args.append(class_id)
    sql+=' ORDER BY cl.name,s.name'; es=c.execute(sql,args).fetchall(); out=[]
    for e in es:
        total,present,pct,status,done,target,complete,streak=progress(e['student_id'],e['class_id'],e['start_date'],e['entry_module'],e['id']); done,target,course_pct=course_completion(e['id'],e['student_id'],e['class_id'],e['start_date']); alert=alert_for(total,pct,status,streak)
        overall_status={'ativa':'Ativa','pausada':'Pausada','transferida':'Transferida','desistente':'Desistente','concluida':'Concluída'}.get(e['status'],e['status'])
        if e['status']!='ativa': status=overall_status; alert=''
        out.append([e['student'],e['class_name'],e['schedule'],e['teacher'],e['start_date'],e['entry_module'],present,total,pct,done,target,status,alert,e['student_id'],course_pct])
    classes=c.execute('SELECT * FROM classes ORDER BY name').fetchall(); c.close(); return out,classes
@app.get('/relatorios')
def reports():
    q=request.args.get('q','').strip(); class_id=request.args.get('class_id',''); rows,cls=report_rows(q,class_id)
    return page('''<section class="card"><h2>Relatório de frequência</h2><p>Acompanhe presença, avanço do conteúdo e situação do curso. A aprovação requer 70% de frequência; três faltas consecutivas reprovam. Conclusão das aulas e aprovação são acompanhadas separadamente.</p><form method="get"><input name="q" value="{{q}}" placeholder="Buscar aluno"><select name="class_id"><option value="">Todas as turmas</option>{% for c in cls %}<option value="{{c.id}}" {% if class_id|string==c.id|string %}selected{% endif %}>{{c.name}}</option>{% endfor %}</select><button>Filtrar</button> <a href="/relatorios">Limpar</a></form><div class="report-actions"><a class="btn" href="/exportar/xlsx?q={{q}}&class_id={{class_id}}">Baixar Excel</a><a class="btn" href="/exportar/pdf?q={{q}}&class_id={{class_id}}">Baixar resumo PDF</a>{% if class_id %}<a class="btn" href="/exportar/lista-frequencia?class_id={{class_id}}">Lista de chamada PDF</a>{% endif %}<a class="btn" href="/backup">Backup</a></div><div class="report-head"><span>Aluno</span><span>Turma</span><span>Presença</span><span>Frequência</span><span>Conteúdo</span><span>Situação</span><span>Alerta</span></div><div class="report-list">{% for r in rows %}<article class="report-card"><div class="report-name-block"><div class="report-name"><a href="/aluno/{{r[13]}}">{{r[0]}}</a></div><div class="report-class">Matrícula: {{r[4]}} · Entrada: {{r[5]}}</div></div><div><span class="report-class">Turma</span><br><b>{{r[1]}}</b></div><div class="report-value"><small>Presenças</small><b>{{r[6]}} / {{r[7]}}</b></div><div class="report-value"><small>Frequência</small><span class="report-pill {{'bad' if r[8]<70 else 'good' if r[8]>=70 and r[11]=='Aprovado' else ''}}">{{r[8]}}%</span></div><div class="report-value"><small>Conteúdo</small><b>{{r[9]}} / {{r[10]}} aulas · {{r[14]}}%</b></div><div class="report-value"><small>Situação</small><span class="report-pill {{'bad' if r[11]=='Reprovado' else 'good' if r[11]=='Aprovado' else ''}}">{{r[11]}}</span></div><div class="report-alert-block"><small class="report-class">Alerta</small><div class="report-alert">{{r[12] or '—'}}</div></div></article>{% else %}<p class="muted">Nenhuma matrícula encontrada.</p>{% endfor %}</div><p class="muted">O progresso usa o total de aulas do curso escolhido para cada turma. Conclusão do conteúdo e aprovação por frequência são acompanhadas separadamente.</p></section>''',rows=rows,cls=cls,q=q,class_id=class_id)

@app.get('/exportar/xlsx')
def export_xlsx():
    import xlsxwriter
    data,_=report_rows(request.args.get('q','').strip(),request.args.get('class_id','')); b=io.BytesIO(); book=xlsxwriter.Workbook(b,{'in_memory':True}); sh=book.add_worksheet('Frequência'); head=book.add_format({'bold':True,'bg_color':'#142b4a','font_color':'white'}); sh.write_row(0,0,['Aluno','Turma','Horário','Professor','Matrícula','Módulo de entrada','Presenças','Aulas chamadas','Frequência %','Aulas concluídas','Aulas do curso','Progresso do curso %','Situação','Alerta'],head)
    for i,row in enumerate(data,1): sh.write_row(i,0,row[:11]+[row[14],row[11],row[12]])
    sh.set_column('A:A',28); sh.set_column('B:D',22); sh.set_column('E:F',20); sh.set_column('G:M',18); book.close(); b.seek(0); return send_file(b,as_attachment=True,download_name='relatorio_masterkey.xlsx',mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

@app.get('/exportar/csv')
def export_csv():
    data,_=report_rows(request.args.get('q','').strip(),request.args.get('class_id','')); buf=io.StringIO(); buf.write('\ufeff'); w=csv.writer(buf,delimiter=';'); w.writerow(['Aluno','Turma','Horário','Professor','Matrícula','Módulo de entrada','Presenças','Aulas registradas','Frequência %','Aulas concluídas','Aulas do curso','Situação','Alerta','Progresso do curso %']); w.writerows([r[:13]+[r[14]] for r in data]); out=io.BytesIO(buf.getvalue().encode('utf-8-sig')); return send_file(out,as_attachment=True,download_name='relatorio_masterkey.csv',mimetype='text/csv')

@app.get('/exportar/lista-frequencia')
def export_attendance_sheet():
    from reportlab.lib.pagesizes import landscape,A4
    from reportlab.pdfgen import canvas
    from reportlab.lib import colors
    from reportlab.lib.utils import ImageReader
    cid=request.args.get('class_id','',type=int)
    c=db(); cl=c.execute('SELECT * FROM classes WHERE id=?',(cid,)).fetchone()
    if not cl: c.close(); return 'Selecione uma turma válida.',404
    roster=c.execute('SELECT s.id,s.name,s.photo_filename,e.start_date FROM enrollments e JOIN students s ON s.id=e.student_id WHERE e.class_id=? ORDER BY s.name',(cid,)).fetchall()
    marks=c.execute('''SELECT e.student_id,m.module,m.lesson,a.mark FROM enrollments e JOIN meetings m ON m.class_id=e.class_id AND m.meeting_date>=e.start_date AND m.status='realizada' LEFT JOIN attendance a ON a.meeting_id=m.id AND a.student_id=e.student_id WHERE e.class_id=?''',(cid,)).fetchall(); c.close()
    grid={}
    for row in marks:
        if row['mark'] in ('P','F'): grid[(row['student_id'],row['module'],row['lesson'])]=row['mark']
    b=io.BytesIO(); width,height=landscape(A4); p=canvas.Canvas(b,pagesize=(width,height)); blue=colors.HexColor('#12396f'); red=colors.HexColor('#e72d43'); pale=colors.HexColor('#edf2fb'); ink=colors.HexColor('#233047')
    positions=modules_for_class(cid); total_lessons=max(1,sum(count for _,count in positions))
    left=22; photo_w=27; name_w=105; start=left+photo_w+name_w; cell_w=(width-left*2-photo_w-name_w)/total_lessons; row_h=28
    # Leave a clear metadata band between the class details and grouped lesson headers.
    header_bottom=height-150
    def draw_heading(page_no):
        p.setFillColor(blue); p.rect(0,height-61,width,61,fill=1,stroke=0)
        p.setFillColor(colors.white); p.setFont('Helvetica-Bold',16); p.drawString(left,height-31,'MasterKey  |  Lista de frequência')
        p.setFont('Helvetica',8.5); p.drawRightString(width-left,height-29,'FOLHA DE CHAMADA  •  '+date.today().strftime('%d/%m/%Y'))
        p.setFillColor(ink); p.setFont('Helvetica-Bold',10); p.drawString(left,height-79,cl['name'])
        p.setFont('Helvetica',8.5); p.drawString(left,height-94,('Professor: '+(cl['teacher'] or '—')+'    •    Horário: '+(cl['schedule'] or '—'))[:95])
        p.drawRightString(width-left,height-94,'Marque P (presente) ou F (falta)')
        y=header_bottom
        p.setFillColor(blue); p.rect(left,y,photo_w+name_w,row_h,fill=1,stroke=0); p.setFillColor(colors.white); p.setFont('Helvetica-Bold',7.5); p.drawString(left+4,y+10,'ALUNO')
        x=start
        for mod,count in positions:
            w=count*cell_w; p.setFillColor(red if mod in ('Word','PowerPoint','Excel') else blue); p.roundRect(x,y+row_h-14,w,14,3,fill=1,stroke=0); p.setFillColor(colors.white); p.setFont('Helvetica-Bold',5.7)
            label={'Segurança Digital':'Seg.','Computação em Nuvem':'Nuvem','Inteligência Artificial':'IA','Windows':'Windows'}.get(mod,mod)
            p.setFont('Helvetica-Bold',4.8 if count==1 and len(label)>5 else 5.7)
            p.drawCentredString(x+w/2,y+row_h-10,label)
            for lesson in range(1,count+1):
                xx=x+(lesson-1)*cell_w; p.setFillColor(pale); p.rect(xx,y,cell_w,row_h-15,fill=1,stroke=0); p.setStrokeColor(colors.HexColor('#d2daea')); p.rect(xx,y,cell_w,row_h-15,fill=0,stroke=1); p.setFillColor(ink); p.setFont('Helvetica',7); p.drawCentredString(xx+cell_w/2,y+6,str(lesson))
            x+=w
        p.setStrokeColor(colors.HexColor('#d9dfeb')); p.line(left, y, width-left, y)
        return y-1
    y=draw_heading(1); rows_per_page=max(1,int((y-39)//row_h))
    for idx,s in enumerate(roster):
        if idx and idx%rows_per_page==0:
            p.setFillColor(colors.HexColor('#768198')); p.setFont('Helvetica',7); p.drawString(left,20,'Legenda: P presente  •  F falta  •  em branco sem registro')
            p.showPage(); y=draw_heading(idx//rows_per_page+1)
        y-=row_h
        if idx%2==0: p.setFillColor(colors.HexColor('#f7f9fd')); p.rect(left,y,width-left*2,row_h,fill=1,stroke=0)
        p.setStrokeColor(colors.HexColor('#e3e8f0')); p.line(left,y,width-left,y)
        fn=s['photo_filename']; photo_path=os.path.join(PHOTO_DIR,fn) if fn and os.path.basename(fn)==fn else ''
        if photo_path and os.path.isfile(photo_path):
            try: p.drawImage(ImageReader(photo_path),left+3,y+3,width=21,height=21,preserveAspectRatio=True,anchor='c',mask='auto')
            except Exception: pass
        else:
            p.setFillColor(pale); p.circle(left+13,y+14,9,fill=1,stroke=0); p.setFillColor(blue); p.setFont('Helvetica-Bold',8); p.drawCentredString(left+13,y+11,s['name'][:1].upper())
        p.setFillColor(ink); p.setFont('Helvetica-Bold',7.4); p.drawString(left+photo_w+3,y+10,s['name'][:27])
        x=start
        for mod,count in positions:
            for lesson in range(1,count+1):
                mark=grid.get((s['id'],mod,lesson))
                if mark:
                    p.setFillColor(colors.HexColor('#17845e') if mark=='P' else red); p.setFont('Helvetica-Bold',8); p.drawCentredString(x+cell_w/2,y+10,mark)
                x+=cell_w
    p.setFillColor(colors.HexColor('#768198')); p.setFont('Helvetica',7); p.drawString(left,20,'Legenda: P presente  •  F falta  •  em branco sem registro')
    p.drawRightString(width-left,20,'Página preparada para impressão em A4 paisagem')
    p.save(); b.seek(0)
    safe=re.sub(r'[^A-Za-z0-9_-]+','_',cl['name']).strip('_') or 'turma'
    return send_file(b,as_attachment=True,download_name=f'lista_frequencia_{safe}.pdf',mimetype='application/pdf')

@app.get('/exportar/pdf')
def export_pdf():
    from reportlab.lib.pagesizes import landscape,A4
    from reportlab.pdfgen import canvas
    data,_=report_rows(request.args.get('q','').strip(),request.args.get('class_id','')); b=io.BytesIO(); p=canvas.Canvas(b,pagesize=landscape(A4)); p.setFont('Helvetica-Bold',16); p.drawString(35,560,'MasterKey - Relatório de frequência'); p.setFont('Helvetica',8); y=540
    headers=['Aluno / turma / professor','Matrícula / horário','Entrada','Pres.','Aulas','Freq.','Concl.','Prev.','Situação','Alerta']; xs=[30,205,335,415,445,480,515,545,575,635]
    for i,h in enumerate(headers): p.drawString(xs[i],y,h)
    for row in data:
        y-=22
        if y<35: p.showPage(); y=560
        vals=[f'{row[0][:22]} / {row[1][:14]} / {row[3][:14]}',f'{row[4]} / {row[2][:12]}',row[5][:12],str(row[6]),str(row[7]),str(row[8])+'%',str(row[9]),str(row[10]),row[11],row[12][:18]]
        for i,v in enumerate(vals): p.drawString(xs[i],y,str(v)[:28])
    p.save(); b.seek(0); return send_file(b,as_attachment=True,download_name='relatorio_masterkey.pdf',mimetype='application/pdf')

@app.route('/backup',methods=['GET','POST'])
def backup():
    if request.method=='POST':
        action=request.form.get('action')
        if action=='create':
            path=create_backup('manual'); audit('criou_backup_manual','backup',None,{'arquivo':os.path.basename(path)}); flash('Cópia de segurança criada.')
        elif action=='restore':
            if request.form.get('confirm')!='sim': flash('Marque a confirmação antes de restaurar.')
            else:
                try:
                    restore_uploaded_database(request.files.get('backup_file')); session.clear(); flash('Backup restaurado. Entre novamente com seu usuário e senha atuais do arquivo restaurado.')
                    return redirect(url_for('login'))
                except (ValueError,sqlite3.Error,OSError) as err: flash(f'Não foi possível restaurar: {err}')
        return redirect(url_for('backup'))
    files=available_backups()
    return page('''<section class="card"><h2>Backup e restauração</h2><p>O sistema cria uma cópia automática por dia enquanto estiver aberto, guarda as 30 mais recentes e também permite salvar uma cópia manual.</p><form method="post"><input type="hidden" name="action" value="create"><button>Criar backup agora</button></form></section><section class="card"><h2>Restaurar uma cópia</h2><p>Envie um arquivo de backup do MasterKey (.db). Antes da restauração, o sistema guarda uma cópia do banco atual nesta pasta.</p><form method="post" enctype="multipart/form-data"><input type="hidden" name="action" value="restore"><p><input type="file" name="backup_file" accept=".db,application/octet-stream" required></p><label><input type="checkbox" name="confirm" value="sim" required> Confirmo que quero substituir os dados atuais pelo backup escolhido.</label><p><button>Validar e restaurar</button></p></form></section><section class="card"><h2>Cópias disponíveis neste computador</h2><div class="scroll"><table><tr><th>Arquivo</th><th>Data</th><th>Tamanho</th><th></th></tr>{% for b in files %}<tr><td>{{b.name}}</td><td>{{b.modified}}</td><td>{{(b.size/1024)|round|int}} KB</td><td><a href="/backup/baixar/{{b.name}}">Baixar</a></td></tr>{% else %}<tr><td colspan="4">Nenhuma cópia criada ainda.</td></tr>{% endfor %}</table></div><p class="muted">Guarde uma cópia baixada em outro local, como um pendrive ou pasta sincronizada. Os backups automáticos ficam no próprio computador.</p></section>''',files=files)

@app.get('/backup/baixar/<path:filename>')
def download_backup(filename):
    allowed={b['name'] for b in available_backups()}
    if filename not in allowed: abort(404)
    return send_from_directory(BACKUP_DIR,filename,as_attachment=True,download_name=filename)

if __name__=='__main__':
    host='0.0.0.0'
    port=5000
    try:
        with socket.create_connection(('127.0.0.1',port),timeout=0.4):
            print('O MasterKey ja esta aberto em http://127.0.0.1:5000')
            raise SystemExit(0)
    except OSError:
        pass

    threading.Thread(target=automatic_backup_loop,daemon=True,name='masterkey-backup').start()

    from waitress import serve

    print()
    print('MasterKey Gestao Escolar iniciado.')
    print('Acesso neste computador:')
    print('http://127.0.0.1:5000')
    try:
        s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
        s.connect(('8.8.8.8',80))
        lan_ip=s.getsockname()[0]
        s.close()
        print('Acesso pelos outros computadores da rede:')
        print(f'http://{lan_ip}:5000')
    except OSError:
        print('Nao foi possivel detectar o IPv4 automaticamente. Consulte ipconfig.')
    print('Mantenha esta janela aberta enquanto o sistema estiver em uso.')
    print('Para abrir pelo VS Code: segure CTRL e clique em um dos enderecos acima.')
    print()
    serve(app, host=host, port=port, threads=8)
