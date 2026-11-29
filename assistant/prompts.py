"""Prompt text sent to Qwen-Image 2.1 (exact wording fixed by the design)."""


def fill_prompt(text: str) -> str:
    t = text.strip()
    if not t:
        return ("Remove the content of the masked area and reconstruct the background so it blends "
                "seamlessly with its surroundings.")
    return (f"In the masked area, add: {t}. Match the lighting, perspective, colours and grain "
            "of the surrounding image.")


def expand_prompt(text: str) -> str:
    t = text.strip()
    if not t:
        return ("Extend the image outward into the empty area, continuing the scene seamlessly with "
                "consistent lighting, perspective and style.")
    return (f"Extend the image outward into the empty area, adding: {t}. Continue the scene seamlessly "
            "with consistent lighting, perspective and style.")


def generate_prompt(text: str) -> str:
    return text.strip()


def plate_prompt(text: str) -> str:
    """Second pass of a new background: where the subject stood, the background alone continues."""
    t = text.strip()
    return (f"Fill the masked area with the background only, continuing this scene seamlessly: {t}. "
            "Empty scene: no people, no person, no subject, no new objects in the masked area. Match the "
            "lighting, perspective, colours and grain of the surrounding image.")


def background_prompt(text: str) -> str:
    t = text.strip()
    return (f"Replace everything except the subject with this background: {t}. Keep the subject exactly "
            "where it is, with the same size and pose. Match the lighting, perspective and colours, and add a "
            "natural contact shadow under the subject.")


ASPECTS = {"density": "brightness", "definition": "contrast", "wb": "white balance", "saturation": "saturation"}


def harmonize_prompt(direction: str, aspects: list[str]) -> str:
    """direction 'subject': the subject adapts to the background; 'background': the reverse."""
    what = ", ".join(ASPECTS[a] for a in aspects) or "brightness, contrast, white balance and saturation"
    if direction == "subject":
        return (f"Relight and colour-grade the subject so it matches the background: same {what} and the same "
                "light direction and colour temperature. Keep the subject's shape, identity, pose and details "
                "unchanged.")
    return (f"Colour-grade the background so it matches the subject: same {what} and the same light and "
            "colour temperature. Keep the background's content and layout unchanged.")
