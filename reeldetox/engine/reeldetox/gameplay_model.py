"""Optional: CLIP on the GPU decides which half of a split screen is filler."""
import logging

log = logging.getLogger("reeldetox")

FILLER = ["a screenshot of an endless runner mobile game",
          "a screenshot of video game gameplay",
          "a car stunt video game",
          "a close-up of someone cutting soap or kinetic sand",
          "a satisfying slime or hydraulic press video"]
MAIN = ["a person talking to the camera", "a clip from a film or TV show",
        "a photo of people", "a news broadcast", "a person cooking or demonstrating something",
        "a screenshot of text"]


class GameplayModel:
    def __init__(self, pretrained="laion2b_s34b_b79k", device=None):
        import open_clip
        import torch
        self.torch = torch
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.model, _, self.prep = open_clip.create_model_and_transforms(
            "ViT-B-32", pretrained=pretrained, device=self.device)
        self.model.eval()
        with torch.no_grad():
            tok = open_clip.get_tokenizer("ViT-B-32")(FILLER + MAIN).to(self.device)
            t = self.model.encode_text(tok)
            self.text = t / t.norm(dim=-1, keepdim=True)

    def __call__(self, images):
        """Probability that each RGB array is filler footage."""
        from PIL import Image
        torch = self.torch
        with torch.no_grad():
            x = torch.stack([self.prep(Image.fromarray(i.copy())) for i in images]).to(self.device)
            f = self.model.encode_image(x)
            f = f / f.norm(dim=-1, keepdim=True)
            p = (self.model.logit_scale.exp() * f @ self.text.T).softmax(dim=-1)
            return p[:, :len(FILLER)].sum(dim=-1).cpu().tolist()


def load(setting):
    if setting is False:
        return None, "off"
    try:
        m = GameplayModel()
        return m, f"on ({m.device})"
    except ImportError:
        return None, "not installed (optional)"
    except Exception as e:
        log.warning("Gameplay model could not start: %s", e)
        return None, f"failed: {e}"
