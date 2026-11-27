from flask import Flask, request, jsonify
from flask_cors import CORS
import sqlite3, os
from datetime import date

app = Flask(__name__)
CORS(app)
DB = os.path.join(os.path.dirname(__file__), 'hostel.db')

def db():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with db() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS rooms(id INTEGER PRIMARY KEY AUTOINCREMENT, room_no TEXT UNIQUE NOT NULL, room_type TEXT NOT NULL DEFAULT 'Shared', capacity INTEGER NOT NULL DEFAULT 1, rent REAL NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'Available');
        CREATE TABLE IF NOT EXISTS tenants(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, phone TEXT, email TEXT, room_id INTEGER, joining_date TEXT NOT NULL, rent REAL NOT NULL DEFAULT 0, deposit REAL NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'Active', FOREIGN KEY(room_id) REFERENCES rooms(id));
        CREATE TABLE IF NOT EXISTS payments(id INTEGER PRIMARY KEY AUTOINCREMENT, tenant_id INTEGER NOT NULL, amount REAL NOT NULL, payment_date TEXT NOT NULL, month TEXT NOT NULL, method TEXT NOT NULL DEFAULT 'Cash', note TEXT, FOREIGN KEY(tenant_id) REFERENCES tenants(id));
        CREATE TABLE IF NOT EXISTS maintenance(id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, room_id INTEGER, priority TEXT NOT NULL DEFAULT 'Medium', status TEXT NOT NULL DEFAULT 'Open', created_at TEXT NOT NULL, description TEXT, FOREIGN KEY(room_id) REFERENCES rooms(id));
        ''')

@app.get('/api/health')
def health(): return jsonify({'status':'ok'})

@app.get('/api/dashboard')
def dashboard():
    with db() as c:
        rooms=c.execute('SELECT COUNT(*) n FROM rooms').fetchone()['n']
        occupied=c.execute("SELECT COUNT(*) n FROM rooms WHERE status='Occupied'").fetchone()['n']
        tenants=c.execute("SELECT COUNT(*) n FROM tenants WHERE status='Active'").fetchone()['n']
        rent_due=c.execute('''SELECT COALESCE(SUM(t.rent),0) total FROM tenants t WHERE t.status='Active' AND NOT EXISTS (SELECT 1 FROM payments p WHERE p.tenant_id=t.id AND p.month=?)''',(date.today().strftime('%Y-%m'),)).fetchone()['total']
        collected=c.execute('SELECT COALESCE(SUM(amount),0) total FROM payments WHERE substr(payment_date,1,7)=?',(date.today().strftime('%Y-%m'),)).fetchone()['total']
        recent=c.execute('''SELECT p.id,p.amount,p.payment_date,p.month,p.method,t.name tenant FROM payments p JOIN tenants t ON t.id=p.tenant_id ORDER BY p.id DESC LIMIT 5''').fetchall()
    return jsonify({'rooms':rooms,'occupied':occupied,'tenants':tenants,'rent_due':rent_due,'collected':collected,'recent':[dict(x) for x in recent]})

@app.get('/api/rooms')
def rooms_list():
    with db() as c: rows=c.execute('SELECT * FROM rooms ORDER BY room_no').fetchall()
    return jsonify([dict(r) for r in rows])

@app.post('/api/rooms')
def rooms_add():
    d=request.json or {}
    try:
        with db() as c:
            c.execute('INSERT INTO rooms(room_no,room_type,capacity,rent,status) VALUES(?,?,?,?,?)',(d['room_no'].strip(),d.get('room_type','Shared'),int(d.get('capacity',1)),float(d.get('rent',0)), 'Available'))
        return jsonify({'message':'Room added'}),201
    except sqlite3.IntegrityError: return jsonify({'error':'Room number already exists'}),400
    except (KeyError,ValueError): return jsonify({'error':'Please provide a valid room number, capacity and rent'}),400

@app.delete('/api/rooms/<int:rid>')
def rooms_delete(rid):
    with db() as c:
        if c.execute('SELECT 1 FROM tenants WHERE room_id=? AND status="Active"',(rid,)).fetchone(): return jsonify({'error':'Room has an active tenant'}),400
        c.execute('DELETE FROM rooms WHERE id=?',(rid,))
    return jsonify({'message':'Room deleted'})

@app.get('/api/tenants')
def tenants_list():
    with db() as c: rows=c.execute('''SELECT t.*,r.room_no FROM tenants t LEFT JOIN rooms r ON r.id=t.room_id ORDER BY t.id DESC''').fetchall()
    return jsonify([dict(r) for r in rows])

@app.post('/api/tenants')
def tenants_add():
    d=request.json or {}
    try:
        with db() as c:
            room_id=int(d['room_id']) if d.get('room_id') else None
            if room_id:
                room=c.execute('SELECT * FROM rooms WHERE id=?',(room_id,)).fetchone()
                if not room or room['status']!='Available': return jsonify({'error':'Selected room is not available'}),400
            c.execute('INSERT INTO tenants(name,phone,email,room_id,joining_date,rent,deposit) VALUES(?,?,?,?,?,?,?)',(d['name'].strip(),d.get('phone',''),d.get('email',''),room_id,d.get('joining_date',date.today().isoformat()),float(d.get('rent',0)),float(d.get('deposit',0))))
            if room_id: c.execute("UPDATE rooms SET status='Occupied' WHERE id=?",(room_id,))
        return jsonify({'message':'Tenant added'}),201
    except (KeyError,ValueError): return jsonify({'error':'Name and valid rent are required'}),400

@app.patch('/api/tenants/<int:tid>/checkout')
def checkout(tid):
    with db() as c:
        t=c.execute('SELECT room_id FROM tenants WHERE id=?',(tid,)).fetchone()
        if not t: return jsonify({'error':'Tenant not found'}),404
        c.execute("UPDATE tenants SET status='Checked out' WHERE id=?",(tid,))
        if t['room_id']: c.execute("UPDATE rooms SET status='Available' WHERE id=?",(t['room_id'],))
    return jsonify({'message':'Tenant checked out'})

@app.get('/api/payments')
def payments_list():
    with db() as c: rows=c.execute('SELECT p.*,t.name tenant FROM payments p JOIN tenants t ON t.id=p.tenant_id ORDER BY p.id DESC').fetchall()
    return jsonify([dict(r) for r in rows])

@app.post('/api/payments')
def payment_add():
    d=request.json or {}
    try:
        with db() as c:
            c.execute('INSERT INTO payments(tenant_id,amount,payment_date,month,method,note) VALUES(?,?,?,?,?,?)',(int(d['tenant_id']),float(d['amount']),d.get('payment_date',date.today().isoformat()),d['month'],d.get('method','Cash'),d.get('note','')))
        return jsonify({'message':'Payment recorded'}),201
    except (KeyError,ValueError,sqlite3.IntegrityError): return jsonify({'error':'Please enter valid payment details'}),400

@app.get('/api/maintenance')
def maintenance_list():
    with db() as c: rows=c.execute('SELECT m.*,r.room_no FROM maintenance m LEFT JOIN rooms r ON r.id=m.room_id ORDER BY m.id DESC').fetchall()
    return jsonify([dict(r) for r in rows])

@app.post('/api/maintenance')
def maintenance_add():
    d=request.json or {}
    if not d.get('title'): return jsonify({'error':'Title is required'}),400
    with db() as c: c.execute('INSERT INTO maintenance(title,room_id,priority,status,created_at,description) VALUES(?,?,?,?,?,?)',(d['title'],d.get('room_id') or None,d.get('priority','Medium'),'Open',date.today().isoformat(),d.get('description','')))
    return jsonify({'message':'Request created'}),201

@app.patch('/api/maintenance/<int:mid>')
def maintenance_update(mid):
    d=request.json or {}
    with db() as c: c.execute('UPDATE maintenance SET status=? WHERE id=?',(d.get('status','In progress'),mid))
    return jsonify({'message':'Request updated'})

if __name__=='__main__':
    init_db()
    app.run(host='0.0.0.0',port=5001,debug=True)
