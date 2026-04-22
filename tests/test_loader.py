from __future__ import annotations

from pathlib import Path

import pytest

from adflow.errors import ValidationError
from adflow.loader import load_plan


class TestLoadPlan:
    def test_load_clean_plan(self, clean_plan_path: Path) -> None:
        plan = load_plan(clean_plan_path)
        assert plan.plan_name == "test-clean"
        assert plan.platform == "meta"
        assert len(plan.campaigns) == 1

    def test_load_nonexistent_file(self) -> None:
        with pytest.raises(ValidationError, match="not found"):
            load_plan("nonexistent.yml")

    def test_load_wrong_extension(self, tmp_path: Path) -> None:
        bad_file = tmp_path / "plan.txt"
        bad_file.write_text("plan_name: test")
        with pytest.raises(ValidationError, match="must be .yml"):
            load_plan(bad_file)

    def test_load_invalid_yaml(self, tmp_path: Path) -> None:
        bad_file = tmp_path / "bad.yml"
        bad_file.write_text("{{{{invalid yaml")
        with pytest.raises(ValidationError, match="Invalid YAML"):
            load_plan(bad_file)

    def test_load_non_mapping(self, tmp_path: Path) -> None:
        bad_file = tmp_path / "list.yml"
        bad_file.write_text("- item1\n- item2")
        with pytest.raises(ValidationError, match="must be a mapping"):
            load_plan(bad_file)

    def test_image_path_resolved_relative(self, clean_plan_path: Path) -> None:
        plan = load_plan(clean_plan_path)
        creative = plan.creatives["hero"]
        # Image path should be resolved relative to plan file directory
        assert Path(creative.image_path).is_absolute() or str(
            clean_plan_path.parent
        ) in creative.image_path

    def test_jinja2_template_rendering(self, tmp_path: Path) -> None:
        # Create a plan with Jinja2 templates in URLs
        img_path = tmp_path / "test.png"
        from PIL import Image

        Image.new("RGB", (1200, 628)).save(img_path)

        plan_content = f"""
plan_name: template-test
platform: meta
account_id: act_123456789
budget_policy:
  daily_cap: 500.00
  currency: USD
campaigns:
  - name: "Test Campaign"
    objective: conversions
    adsets:
      - name: "Test AdSet"
        daily_budget: 50.00
        targeting:
          geos: ["US"]
        ads:
          - name: "Test Ad"
            creative_ref: hero
creatives:
  hero:
    type: image
    image_path: {img_path}
    primary_text: "Test"
    headline: "Test"
    url: "https://example.com?utm_source={{{{platform}}}}&utm_campaign={{{{plan_name}}}}"
"""
        plan_file = tmp_path / "plan.yml"
        plan_file.write_text(plan_content)

        plan = load_plan(plan_file)
        creative = plan.creatives["hero"]
        assert "utm_source=meta" in creative.url
        assert "utm_campaign=template-test" in creative.url
