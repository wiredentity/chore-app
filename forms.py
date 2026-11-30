from flask_wtf import FlaskForm
from wtforms import BooleanField, PasswordField, StringField, SubmitField
from wtforms.validators import DataRequired, EqualTo, Length, Regexp


class RegisterForm(FlaskForm):
    username = StringField(
        "Username",
        validators=[
            DataRequired(),
            Length(min=3, max=30),
            Regexp(r"^[A-Za-z0-9_]+$", message="Use letters, numbers, and underscores only."),
        ],
    )
    password = PasswordField("Password", validators=[DataRequired(), Length(min=8, max=128)])
    confirm_password = PasswordField(
        "Confirm password",
        validators=[DataRequired(), EqualTo("password", message="Passwords must match.")],
    )
    submit = SubmitField("Create account")


class LoginForm(FlaskForm):
    username = StringField("Username", validators=[DataRequired(), Length(min=3, max=30)])
    password = PasswordField("Password", validators=[DataRequired(), Length(max=128)])
    remember_me = BooleanField("Remember me for 2 weeks")
    submit = SubmitField("Log in")


class DeleteAccountForm(FlaskForm):
    password = PasswordField("Current password", validators=[DataRequired(), Length(max=128)])
    submit = SubmitField("Delete my account")


class CreateHouseholdForm(FlaskForm):
    name = StringField("Household name", validators=[DataRequired(), Length(max=60)])
    submit = SubmitField("Create household")


class JoinHouseholdForm(FlaskForm):
    join_code = StringField(
        "Join code",
        validators=[
            DataRequired(),
            Length(min=8, max=8),
            Regexp(r"^[A-Za-z0-9]{8}$", message="Enter the 8-character household code."),
        ],
    )
    submit = SubmitField("Join household")
