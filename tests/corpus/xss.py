"""Labelled corpus for reflected XSS in Flask/Jinja (CWE-79)."""
from flask import render_template, render_template_string
from markupsafe import Markup, escape


def vuln_markup_param(username):
    return Markup(f"<p>Welcome {username}</p>")


def vuln_markup_concat(comment):
    return Markup("<div>" + comment + "</div>")


def vuln_render_template_string(name):
    return render_template_string("<h1>Hello " + name + "</h1>")


def safe_markup_literal():
    return Markup("<p>Static, trusted markup</p>")


def safe_escape(username):
    return escape(username)


def safe_render_template(username):
    # a static template file with context is auto-escaped -> safe
    return render_template("profile.html", username=username)
