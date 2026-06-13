import os
from flask import Flask, render_template, redirect, url_for, flash, request, jsonify
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from flask_wtf import FlaskForm
from wtforms import StringField, PasswordField, TextAreaField, SubmitField
from wtforms.validators import DataRequired, Length, EqualTo
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime, timedelta
import re

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'dev-secret-key-change-in-prod')
app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get('DATABASE_URL', 'sqlite:///app.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = 'login'

# ------------------- Models -------------------
class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=True)
    password_hash = db.Column(db.String(200), nullable=False)
    plans = db.relationship('Plan', backref='user', lazy=True)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

class Plan(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    week_start = db.Column(db.Date, nullable=False)
    total_footprint = db.Column(db.Float, default=0.0)
    actions = db.relationship('Action', backref='plan', lazy=True, cascade='all, delete-orphan')

class Action(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    plan_id = db.Column(db.Integer, db.ForeignKey('plan.id'), nullable=False)
    description = db.Column(db.String(300), nullable=False)
    action_type = db.Column(db.String(100))  # e.g., 'bike', 'swap', 'secondhand'
    completed = db.Column(db.Boolean, default=False)
    completed_at = db.Column(db.DateTime, nullable=True)

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

# ------------------- Forms -------------------
class LoginForm(FlaskForm):
    username = StringField('Username', validators=[DataRequired()])
    password = PasswordField('Password', validators=[DataRequired()])
    submit = SubmitField('Log In')

class RegisterForm(FlaskForm):
    username = StringField('Username', validators=[DataRequired(), Length(min=2, max=80)])
    email = StringField('Email', validators=[DataRequired()])
    password = PasswordField('Password', validators=[DataRequired()])
    confirm = PasswordField('Confirm Password', validators=[DataRequired(), EqualTo('password')])
    submit = SubmitField('Register')

class PurchaseForm(FlaskForm):
    purchases_text = TextAreaField('Paste your receipt or credit card statement here', 
                                    validators=[DataRequired(), Length(max=2000)],
                                    render_kw={'rows': 8, 'placeholder': 'e.g.\nCoffee at Starbucks $5.50\nGas station $45.00\nGroceries $80.00\nUber ride $12.00'})
    submit = SubmitField('Generate Offset Plan')

# ------------------- Carbon Logic (simulated AI) -------------------
# Simple keyword-based carbon footprint estimation and action generation
FOOTPRINT_RATES = {
    'coffee': 0.3,   # kg CO2 per dollar
    'gas': 0.8,
    'uber': 0.6,
    'ride': 0.6,
    'groceries': 0.4,
    'food': 0.5,
    'clothing': 0.7,
    'electronics': 0.9,
    'default': 0.5
}

ACTION_TEMPLATES = {
    'coffee': ["Switch to a reusable cup – saves ~0.2 kg CO2 per coffee", "Try a plant-based milk latte – reduces emissions by 40%"],
    'gas': ["Take the bus one day this week instead of driving", "Carpool with a friend – reduces per-person emissions by half"],
    'uber': ["Bike for short trips under 3 miles – saves 1 kg CO2 per trip", "Walk if it's less than 20 min – zero emissions"],
    'groceries': ["Buy local produce – cuts transport emissions by 30%", "Plan a meat-free Monday – saves ~8 kg CO2 per week"],
    'food': ["Reduce food waste by meal prepping – saves 3 kg CO2 per week", "Try a vegetarian meal once a day"],
    'clothing': ["Shop secondhand for your next clothing purchase – saves up to 5 kg CO2 per item", "Repair instead of replace – extends garment life by 50%"],
    'electronics': ["Buy refurbished electronics – embeds 40% less carbon", "Unplug devices when not in use – saves 0.5 kg CO2 per day"],
    'default': ["Plant a tree (via a local organization) – offsets 20 kg CO2 per year", "Switch to a renewable energy plan – cuts household carbon by 30%"]
}

def estimate_footprint(purchase_text):
    # Extract items: lines with a dollar amount
    lines = purchase_text.split('\n')
    total_footprint = 0.0
    for line in lines:
        line = line.strip()
        if not line:
            continue
        # Match optional dollar sign and number
        match = re.search(r'(\$?)(\d+\.?\d*)', line)
        if match:
            amount = float(match.group(2))
            # Determine category by keywords in line
            category = 'default'
            lower_line = line.lower()
            for kw in FOOTPRINT_RATES:
                if kw in lower_line:
                    category = kw
                    break
            rate = FOOTPRINT_RATES[category]
            footprint = amount * rate
            total_footprint += footprint
    return round(total_footprint, 2)

def generate_actions(purchase_text):
    lines = purchase_text.split('\n')
    actions = []
    seen_categories = set()
    for line in lines:
        if not line.strip():
            continue
        lower_line = line.lower()
        for kw, templates in ACTION_TEMPLATES.items():
            if kw in lower_line and kw not in seen_categories:
                actions.extend(templates)
                seen_categories.add(kw)
                break
    # Always add at least 3 default actions if none found
    if len(actions) < 3:
        actions.extend(ACTION_TEMPLATES['default'][:3-len(actions)])
    # Deduplicate while preserving order
    unique_actions = []
    for a in actions:
        if a not in unique_actions:
            unique_actions.append(a)
    return unique_actions[:5]  # max 5 actions per week

# ------------------- Routes -------------------
@app.route('/')
def index():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    return render_template('index.html', form=LoginForm())

@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    form = LoginForm()
    if form.validate_on_submit():
        user = User.query.filter_by(username=form.username.data).first()
        if user and user.check_password(form.password.data):
            login_user(user)
            flash('Logged in successfully.', 'success')
            return redirect(url_for('dashboard'))
        flash('Invalid username or password.', 'danger')
    return render_template('index.html', form=form)

@app.route('/register', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    form = RegisterForm()
    if form.validate_on_submit():
        existing = User.query.filter_by(username=form.username.data).first()
        if existing:
            flash('Username already taken.', 'danger')
            return render_template('index.html', form=LoginForm(), register_form=form)
        user = User(username=form.username.data, email=form.email.data)
        user.set_password(form.password.data)
        db.session.add(user)
        db.session.commit()
        flash('Account created! You can now log in.', 'success')
        return redirect(url_for('login'))
    return render_template('index.html', form=LoginForm(), register_form=form)

@app.route('/logout')
@login_required
def logout():
    logout_user()
    flash('Logged out.', 'info')
    return redirect(url_for('index'))

@app.route('/dashboard', methods=['GET', 'POST'])
@login_required
def dashboard():
    form = PurchaseForm()
    if form.validate_on_submit():
        purchases_text = form.purchases_text.data
        footprint = estimate_footprint(purchases_text)
        # Get current week start (Monday)
        today = datetime.utcnow().date()
        week_start = today - timedelta(days=today.weekday())
        # Create new plan
        plan = Plan(user_id=current_user.id, week_start=week_start, total_footprint=footprint)
        db.session.add(plan)
        db.session.flush()  # get plan.id
        actions_text = generate_actions(purchases_text)
        for desc in actions_text:
            # Determine action_type from keywords
            atype = 'other'
            if 'bike' in desc.lower() or 'bus' in desc.lower() or 'walk' in desc.lower():
                atype = 'transport'
            elif 'secondhand' in desc.lower() or 'repair' in desc.lower():
                atype = 'consumption'
            elif 'plant' in desc.lower() or 'tree' in desc.lower():
                atype = 'offset'
            elif 'meat' in desc.lower() or 'vegetarian' in desc.lower():
                atype = 'diet'
            action = Action(plan_id=plan.id, description=desc, action_type=atype)
            db.session.add(action)
        db.session.commit()
        flash(f'Offset plan generated! Estimated footprint: {footprint} kg CO2.', 'success')
        return redirect(url_for('view_plan', plan_id=plan.id))
    # Get latest plans for user
    plans = Plan.query.filter_by(user_id=current_user.id).order_by(Plan.created_at.desc()).all()
    return render_template('dashboard.html', form=form, plans=plans)

@app.route('/plan/<int:plan_id>')
@login_required
def view_plan(plan_id):
    plan = Plan.query.get_or_404(plan_id)
    if plan.user_id != current_user.id:
        flash('Access denied.', 'danger')
        return redirect(url_for('dashboard'))
    return render_template('dashboard.html', plan_detail=plan)

@app.route('/action/<int:action_id>/toggle', methods=['POST'])
@login_required
def toggle_action(action_id):
    action = Action.query.get_or_404(action_id)
    plan = Plan.query.get(action.plan_id)
    if plan.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    action.completed = not action.completed
    action.completed_at = datetime.utcnow() if action.completed else None
    db.session.commit()
    return jsonify({'completed': action.completed})

@app.route('/plan/<int:plan_id>/share')
@login_required
def share_plan(plan_id):
    plan = Plan.query.get_or_404(plan_id)
    if plan.user_id != current_user.id:
        flash('Access denied.', 'danger')
        return redirect(url_for('dashboard'))
    # Generate a shareable text card (simulate)
    actions_completed = sum(1 for a in plan.actions if a.completed)
    total_actions = len(plan.actions)
    card = f"""🌍 My Carbon Offset Plan - Week of {plan.week_start}
Footprint offset: {plan.total_footprint} kg CO2
Actions completed: {actions_completed}/{total_actions}
Actions:
"""
    for a in plan.actions:
        status = '✅' if a.completed else '⬜'
        card += f"{status} {a.description}\n"
    return render_template('dashboard.html', share_text=card, plan_id=plan_id)

@app.route('/delete_plan/<int:plan_id>', methods=['POST'])
@login_required
def delete_plan(plan_id):
    plan = Plan.query.get_or_404(plan_id)
    if plan.user_id != current_user.id:
        flash('Access denied.', 'danger')
        return redirect(url_for('dashboard'))
    db.session.delete(plan)
    db.session.commit()
    flash('Plan deleted.', 'info')
    return redirect(url_for('dashboard'))

# ------------------- Error handlers -------------------
@app.errorhandler(404)
def not_found(e):
    return render_template('index.html', error='404'), 404

@app.errorhandler(500)
def server_error(e):
    return render_template('index.html', error='500'), 500

# ------------------- Init DB -------------------
with app.app_context():
    db.create_all()

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=True)
# hmm
# nudge
