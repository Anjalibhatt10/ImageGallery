from flask import Flask, render_template, request, redirect, send_from_directory, url_for, session, flash, jsonify
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime
import os, zipfile, io, uuid
from flask import send_file

app = Flask(__name__)
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///database.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['UPLOAD_FOLDER'] = 'uploads'
app.config['SECRET_KEY'] = 'your_secret_key_here'

os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

db = SQLAlchemy(app)

# ── Models ───────────────────────────────────────────────

class User(db.Model):
    id       = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(100), unique=True, nullable=False)
    password = db.Column(db.String(200), nullable=False)
    files    = db.relationship('File', backref='owner', lazy=True)

class Album(db.Model):
    id      = db.Column(db.Integer, primary_key=True)
    name    = db.Column(db.String(100), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    files   = db.relationship('File', backref='album', lazy=True)

class File(db.Model):
    id          = db.Column(db.Integer, primary_key=True)
    filename    = db.Column(db.String(200), nullable=False)
    caption     = db.Column(db.String(300), default='')
    tags        = db.Column(db.String(300), default='')
    is_public   = db.Column(db.Boolean, default=False)
    is_favourite= db.Column(db.Boolean, default=False)
    file_size   = db.Column(db.Integer, default=0)
    share_token = db.Column(db.String(100), default='')
    uploaded_at = db.Column(db.DateTime, default=datetime.utcnow)
    user_id     = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    album_id    = db.Column(db.Integer, db.ForeignKey('album.id'), nullable=True)

with app.app_context():
    db.create_all()

# ── Helpers ──────────────────────────────────────────────

def login_required(f):
    from functools import wraps
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user_id' not in session:
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated

# ── Auth ─────────────────────────────────────────────────

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        if User.query.filter_by(username=username).first():
            flash('Username already exists!', 'danger')
            return redirect(url_for('register'))
        new_user = User(username=username, password=generate_password_hash(password))
        db.session.add(new_user)
        db.session.commit()
        flash('Registered! Please log in.', 'success')
        return redirect(url_for('login'))
    return render_template('register.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        user = User.query.filter_by(username=request.form['username']).first()
        if user and check_password_hash(user.password, request.form['password']):
            session['user_id']  = user.id
            session['username'] = user.username
            return redirect(url_for('index'))
        flash('Invalid credentials!', 'danger')
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

# ── Gallery ──────────────────────────────────────────────

@app.route('/')
@login_required
def index():
    q       = request.args.get('q', '')
    tag     = request.args.get('tag', '')
    album_id= request.args.get('album', '')
    fav     = request.args.get('fav', '')

    query = File.query.filter_by(user_id=session['user_id'])

    if q:
        query = query.filter(File.filename.ilike(f'%{q}%'))
    if tag:
        query = query.filter(File.tags.ilike(f'%{tag}%'))
    if album_id:
        query = query.filter_by(album_id=album_id)
    if fav:
        query = query.filter_by(is_favourite=True)

    files  = query.order_by(File.uploaded_at.desc()).all()
    albums = Album.query.filter_by(user_id=session['user_id']).all()
    total  = File.query.filter_by(user_id=session['user_id']).count()
    fav_count = File.query.filter_by(user_id=session['user_id'], is_favourite=True).count()

    return render_template('index.html',
        files=files, albums=albums,
        total=total, fav_count=fav_count,
        username=session['username'],
        q=q, tag=tag, selected_album=album_id, fav=fav)

# ── Upload ───────────────────────────────────────────────

@app.route('/uploads', methods=['POST'])
@login_required
def uploads():
    files    = request.files.getlist('file')
    album_id = request.form.get('album_id') or None
    tags     = request.form.get('tags', '')
    caption  = request.form.get('caption', '')

    for file in files:
        if file and file.filename:
            filename = file.filename
            path     = os.path.join(app.config['UPLOAD_FOLDER'], filename)
            file.save(path)
            size = os.path.getsize(path)
            new_file = File(
                filename=filename, user_id=session['user_id'],
                album_id=album_id, tags=tags, caption=caption,
                file_size=size, share_token=str(uuid.uuid4())
            )
            db.session.add(new_file)
    db.session.commit()
    flash('Images uploaded!', 'success')
    return redirect(url_for('index'))

# ── File actions ─────────────────────────────────────────

@app.route('/uploaded_file/<filename>')
def uploaded_file(filename):
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename)

@app.route('/download/<filename>')
@login_required
def download(filename):
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename, as_attachment=True)

@app.route('/delete/<int:file_id>', methods=['POST'])
@login_required
def delete(file_id):
    file = File.query.get_or_404(file_id)
    if file.user_id != session['user_id']:
        flash('Unauthorized!', 'danger')
        return redirect(url_for('index'))
    path = os.path.join(app.config['UPLOAD_FOLDER'], file.filename)
    if os.path.exists(path):
        os.remove(path)
    db.session.delete(file)
    db.session.commit()
    flash('Image deleted!', 'success')
    return redirect(url_for('index'))

@app.route('/favourite/<int:file_id>', methods=['POST'])
@login_required
def toggle_favourite(file_id):
    file = File.query.get_or_404(file_id)
    if file.user_id == session['user_id']:
        file.is_favourite = not file.is_favourite
        db.session.commit()
    return redirect(request.referrer or url_for('index'))

@app.route('/toggle_public/<int:file_id>', methods=['POST'])
@login_required
def toggle_public(file_id):
    file = File.query.get_or_404(file_id)
    if file.user_id == session['user_id']:
        file.is_public = not file.is_public
        db.session.commit()
    return redirect(request.referrer or url_for('index'))

# ── Bulk download as ZIP ─────────────────────────────────

@app.route('/download_all')
@login_required
def download_all():
    files = File.query.filter_by(user_id=session['user_id']).all()
    buf   = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as zf:
        for f in files:
            path = os.path.join(app.config['UPLOAD_FOLDER'], f.filename)
            if os.path.exists(path):
                zf.write(path, f.filename)
    buf.seek(0)
    return send_file(buf, download_name='gallery.zip', as_attachment=True)

# ── Albums ───────────────────────────────────────────────

@app.route('/album/create', methods=['POST'])
@login_required
def create_album():
    name = request.form.get('name', '').strip()
    if name:
        db.session.add(Album(name=name, user_id=session['user_id']))
        db.session.commit()
        flash(f'Album "{name}" created!', 'success')
    return redirect(url_for('index'))

@app.route('/album/delete/<int:album_id>', methods=['POST'])
@login_required
def delete_album(album_id):
    album = Album.query.get_or_404(album_id)
    if album.user_id == session['user_id']:
        for f in album.files:
            f.album_id = None
        db.session.delete(album)
        db.session.commit()
        flash('Album deleted!', 'success')
    return redirect(url_for('index'))

# ── Share ────────────────────────────────────────────────

@app.route('/share/<token>')
def share_image(token):
    file = File.query.filter_by(share_token=token, is_public=True).first_or_404()
    return render_template('share.html', file=file)

if __name__ == '__main__':
    app.run(debug=True)