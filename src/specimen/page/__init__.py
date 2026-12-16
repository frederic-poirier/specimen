"""Specimen pages: one HTML file showing indexed fonts with embedded subsets."""

from .model import FaceCard, FamilyCard, Page, gather
from .render import render

__all__ = ["FaceCard", "FamilyCard", "Page", "gather", "render"]
