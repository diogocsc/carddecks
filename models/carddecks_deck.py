# -*- coding: utf-8 -*-
from odoo import fields, models, api

# Short display names per UI language, keyed by ISO prefix.
_LANGUAGE_NAMES = {
    'pt': {'pt': 'Português', 'en': 'Portuguese'},
    'en': {'pt': 'Inglês', 'en': 'English'},
    'es': {'pt': 'Espanhol', 'en': 'Spanish'},
    'fr': {'pt': 'Francês', 'en': 'French'},
}

# Stopwords for the language suggestion: enough to tell a
# Portuguese-only deck (Papo a Papo) from an English-only one
# from the stored card texts, without any OCR dependency.
_STOPWORDS = {
    'pt': {'o', 'a', 'de', 'que', 'e', 'do', 'da', 'em', 'um', 'para',
           'com', 'não', 'uma', 'os', 'no', 'se', 'na', 'por', 'mais',
           'as', 'dos', 'como', 'mas', 'ao', 'das', 'tem', 'seu', 'sua',
           'ou', 'ser', 'quando', 'muito', 'já', 'eu', 'também', 'só',
           'pelo', 'pela', 'até', 'isso', 'entre', 'depois', 'sem',
           'quem', 'me', 'você', 'tu', 'te', 'qual', 'era', 'está',
           'estão', 'foi', 'são', 'era', 'teu', 'tua', 'nosso', 'nossa'},
    'en': {'the', 'of', 'and', 'a', 'to', 'in', 'is', 'you', 'that',
           'it', 'was', 'for', 'on', 'are', 'as', 'with', 'they', 'at',
           'be', 'this', 'have', 'from', 'or', 'one', 'by', 'but',
           'not', 'what', 'all', 'we', 'when', 'your', 'can', 'there',
           'an', 'which', 'she', 'do', 'how', 'their', 'if', 'will',
           'about', 'out', 'then', 'them', 'these', 'so', 'some',
           'her', 'would', 'make', 'like', 'into', 'has', 'look',
           'more', 'see', 'way', 'could', 'people', 'my', 'than'},
}


class Deck(models.Model):
    _name = "carddecks.deck"
    _description = "Deck"
    _inherit = "carddecks.imageurl"

    name = fields.Char(required=True, translate=True)
    cards = fields.One2many("carddecks.card", "deck", "Cards")
    description = fields.Char(translate=True)
    category = fields.Many2one('carddecks.category')
    total_cards = fields.Integer(compute="_compute_total_cards")
    url = fields.Char("Entry Card Image URL", help="Card that shows when we load the game for the first time")
    image = fields.Binary(string="Image", store=True, attachment=False)
    language_ids = fields.Many2many(
        "res.lang", "carddecks_deck_language_rel", "deck_id", "lang_id",
        string="Languages",
        domain=[("active", "=", True)],
        default=lambda self: self.env["res.lang"].search(
            [("active", "=", True)]).ids,
        help="Languages this deck is available in. Leave empty to "
             "mean every installed language (decks created before "
             "this field existed). Remove a language when the deck "
             "only exists in the others, e.g. Papo a Papo is "
             "Portuguese only.")

    is_public = fields.Boolean(compute="_compute_is_public",
                               help="If True, the deck will be presented in the public website",
                               readonly=False,  # we can manually edit it
                               store=True)

    @api.depends("category.partner")
    def _compute_is_public(self):
        for deck in self:
            deck.is_public = not deck.category.partner

    def _compute_total_cards(self):
        for deck in self:
            deck.total_cards = len(deck.cards)

    @api.depends("url")
    @api.onchange('url')
    def _compute_image(self):
        for record in self:
            image = None
            if record.url:
                image = self.get_image_from_url(record.url)
            record.update({"image": image})


    # -- Deck languages -------------------------------------------
    def installed_languages(self):
        """Active (installed) languages, stable order."""
        return self.env["res.lang"].sudo().search(
            [("active", "=", True)], order="id")

    def available_languages(self):
        """Languages this deck exists in; empty means all installed."""
        self.ensure_one()
        # sudo: visitors may not have read access on res.lang
        return self.sudo().language_ids or self.installed_languages()

    def language_codes(self):
        """ISO prefixes, e.g. ['pt'] or ['pt', 'en']."""
        self.ensure_one()
        codes = []
        for lang in self.available_languages():
            code = (lang.code or "")[:2].lower()
            if code and code not in codes:
                codes.append(code)
        return codes

    def is_language_restricted(self):
        """True when the deck is not available in every language."""
        self.ensure_one()
        return bool(self.language_ids) and len(
            self.available_languages()) < len(self.installed_languages())

    def is_available_in(self, lang_code):
        self.ensure_one()
        if not lang_code:
            return True
        return (lang_code or "")[:2].lower() in self.language_codes()

    def language_label(self, ui_lang=None):
        """'Português' / 'Portuguese', 'Português · Inglês', ..."""
        self.ensure_one()
        ui = (ui_lang or self.env.context.get("lang") or "pt")[:2].lower()
        names = []
        for lang in self.available_languages():
            code = (lang.code or "")[:2].lower()
            name = _LANGUAGE_NAMES.get(code, {}).get(ui) or lang.name
            if name not in names:
                names.append(name)
        return " · ".join(names)

    def language_notice(self, ui_lang=None):
        """Sentence when the UI language is not a deck language."""
        self.ensure_one()
        ui = (ui_lang or self.env.context.get("lang") or "pt")[:2].lower()
        if self.is_available_in(ui):
            return False
        label = self.language_label(ui)
        if ui == "en":
            return "This deck is only available in %s." % label
        return "Este baralho está disponível apenas em %s." % label

    @staticmethod
    def _detect_text_language(texts):
        """'pt'/'en'/None from stopword scoring of card texts."""
        import re
        scores = {code: 0 for code in _STOPWORDS}
        for text in texts:
            for word in re.findall(r"[^\W\d_]+", (text or "").lower()):
                for code, words in _STOPWORDS.items():
                    if word in words:
                        scores[code] += 1
        best = max(scores, key=scores.get)
        if scores[best] < 3:
            return None
        others = [v for k, v in scores.items() if k != best]
        if others and scores[best] < 2 * max(others):
            return None
        return best

    def suggested_language_codes(self):
        """Suggestion only, never applied automatically.

        Based on the stored card texts: if PT and EN texts differ,
        the deck exists in both; if they are the same text, detect
        that text's language. Decks whose cards are mostly images
        with the text inside the image return [] (no OCR library
        is guaranteed on the server; the creator confirms).
        """
        self.ensure_one()
        cards = self.sudo().cards
        if not cards:
            return []
        image_only = cards.filtered(
            lambda c: c.url and not c.image_has_text_below)
        if len(image_only) > len(cards) / 2:
            return []
        texts = {}
        for code, lang in (("pt", "pt_PT"), ("en", "en_US")):
            texts[code] = [t.strip() for t in cards.with_context(
                lang=lang).mapped("cardText") if t and t.strip()]
        if not texts["pt"] and not texts["en"]:
            return []
        if texts["pt"] and texts["en"] and texts["pt"] != texts["en"]:
            return ["pt", "en"]
        detected = self._detect_text_language(
            texts["pt"] or texts["en"])
        return [detected] if detected else []
