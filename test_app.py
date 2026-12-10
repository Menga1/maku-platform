"""
MAKU test suite
================
Covers all 5 risk_engine.py modules and their handoff into ai_advisor.py.
Per the project's Mathematical Isolation rule, these tests exercise the
engine functions directly (not the Streamlit pages, which are UI-only).

Run with:
    pytest
or:
    pytest -v test_app.py
"""

import pytest
from unittest.mock import patch, MagicMock

import streamlit as st

from risk_engine import (
    calculate_solar_albedo_heat_risk,
    calculate_marine_humidex_risk,
    calculate_underground_kinetic_risk,
    calculate_high_rise_kinetic_risk,
    calculate_datacenter_kinetic_risk,
    calculate_wind_energy_kinetic_risk,
    calculate_mining_quarrying_kinetic_risk,
    calculate_marine_port_kinetic_risk,
    noise_dose_percent,
    whole_body_vibration_a8,
    corroded_capacity_pct,
    calculate_iso7243_heat_stress,
    recommended_work_rest_ratio,
    get_stop_work_triggers,
    STOP_WORK_TRIGGERS,
    CLOTHING_ADJUSTMENT_FACTOR_C,
    CLOTHING_REQUIRES_PHYSIOLOGICAL_MONITORING,
)
from risk_matrix import (
    matrix_score,
    matrix_band,
    severity_from_band,
    likelihood_from_margin,
    score_hazard,
    aggregate_risk_matrix,
    apply_controls_residual_risk,
)
from ai_advisor import (
    get_controls, generate_narrative, get_regulatory_references, get_bibliography, CONTROLS_MAP,
    translate_narrative, generate_daily_briefing, predict_forecast_breach,
    generate_predictive_alert, classify_api_error,
)
from regulatory_references import (
    get_references, get_further_reading, REGULATORY_REFERENCES,
    FORMULA_STANDARDS_MAP, get_formula_standard, get_all_formula_standards,
)
from regulatory_country_thresholds import (
    get_country_thresholds, is_midday_outdoor_ban_active, get_regulatory_profile, resolve_heat_stress_limit,
)
from ui_helpers import _build_report_pdf, HSE_DISCLAIMER_TEXT, render_hse_disclaimer, render_regulatory_badge
from analytics import (
    log_assessment, get_log_dataframe, merge_uploaded_csv,
    monthly_summary, build_monthly_excel, LOG_COLUMNS,
    log_audit_event, get_audit_log_dataframe, verify_audit_log_integrity,
    AUDIT_EVENT_LOGIN_SUCCESS, AUDIT_EVENT_THRESHOLD_OVERRIDE,
    set_org_context, get_org_context, DEFAULT_ORGANIZATION, DEFAULT_PROJECT,
    build_evidence_traceability,
)
from data_feeds import (
    fetch_solar_forecast, fetch_offshore_forecast, DataFeedError,
    fetch_live_weather_universal, _mock_universal_weather,
)
import tenancy


@pytest.fixture(autouse=True)
def _act_as_platform_admin(monkeypatch):
    """These legacy suites test the risk engine, logging, reports and auth -
    not tenant isolation - and they clear st.session_state freely. They run
    as a platform administrator (allowed everywhere). Tenant isolation has
    its own suite in tests/test_tenancy.py, which runs as real members."""
    monkeypatch.setattr(tenancy, "principal_from_session",
                        lambda st_module: tenancy.Principal("test.admin", platform_admin=True))


import auth
from regulatory_country_thresholds import (
    get_threshold_category_badge, THRESHOLD_CATEGORY_META, REGULATORY_PROFILES,
)
import ai_advisor


REQUIRED_KEYS = {"module", "risk_band", "primary_hazard", "drivers", "safety_override"}


def _assert_standard_shape(result: dict):
    """Every module's return dict must carry the shared ai_advisor-compatible fields."""
    missing = REQUIRED_KEYS - result.keys()
    assert not missing, f"Missing compatibility fields: {missing}"
    assert result["module"] in CONTROLS_MAP, f"No CONTROLS_MAP entry for module {result['module']!r}"
    assert isinstance(result["safety_override"], bool)
    assert isinstance(result["drivers"], dict) and result["drivers"]


# ---------------------------------------------------------------------------
# Module 1: Solar (Desert)
# ---------------------------------------------------------------------------

class TestSolar:
    def test_low_risk_shape(self):
        r = calculate_solar_albedo_heat_risk(ghi=300, uv_index=3, ambient_temp=24, surface_type="pure_desert_sand")
        _assert_standard_shape(r)
        assert r["risk_level"] == "LOW"
        assert r["safety_override"] is False

    def test_critical_via_high_temp(self):
        r = calculate_solar_albedo_heat_risk(ghi=1100, uv_index=6, ambient_temp=48, surface_type="silicon_pv_panels")
        assert r["risk_level"] == "CRITICAL"
        assert r["override_required"] is True

    def test_critical_via_uv_alone(self):
        r = calculate_solar_albedo_heat_risk(ghi=200, uv_index=11, ambient_temp=25, surface_type="pure_desert_sand")
        assert r["risk_level"] == "CRITICAL"

    def test_unknown_surface_falls_back_to_default_albedo(self):
        r = calculate_solar_albedo_heat_risk(ghi=500, uv_index=5, ambient_temp=30, surface_type="not_a_real_surface")
        assert r["drivers"]["Albedo factor applied"] == pytest.approx(0.25)

    def test_pipeline_into_ai_advisor(self):
        r = calculate_solar_albedo_heat_risk(ghi=950, uv_index=9, ambient_temp=42, surface_type="hybrid_assembly_zone")
        controls = get_controls(r)
        assert isinstance(controls, list) and controls
        for lang in ("fr", "en"):
            narrative = generate_narrative(r, controls, api_key=None, lang=lang)
            assert isinstance(narrative, str) and narrative


# ---------------------------------------------------------------------------
# Module 2: Offshore (Marine)
# ---------------------------------------------------------------------------

class TestOffshore:
    def test_low_risk_normal_wind(self):
        r = calculate_marine_humidex_risk(ambient_temp=24, relative_humidity=55, wind_speed=8)
        _assert_standard_shape(r)
        assert r["risk_band"] == "Low"
        assert r["wind_risk_status"] == "Normal Operations"
        assert r["safety_override"] is False

    def test_wind_restricted_band(self):
        r = calculate_marine_humidex_risk(ambient_temp=25, relative_humidity=60, wind_speed=20)
        assert r["wind_risk_status"] == "Restricted - Monitor Closely"

    def test_wind_suspended_forces_override(self):
        r = calculate_marine_humidex_risk(ambient_temp=25, relative_humidity=60, wind_speed=27)
        assert r["wind_risk_status"] == "Suspended - Crane/Lifting Danger"
        assert r["safety_override"] is True

    def test_extreme_humidex_forces_override(self):
        r = calculate_marine_humidex_risk(ambient_temp=34, relative_humidity=98, wind_speed=5)
        assert r["risk_band"] == "Extreme"
        assert r["safety_override"] is True

    def test_pipeline_into_ai_advisor(self):
        r = calculate_marine_humidex_risk(ambient_temp=33, relative_humidity=92, wind_speed=15)
        controls = get_controls(r)
        assert isinstance(controls, list) and controls
        for lang in ("fr", "en"):
            narrative = generate_narrative(r, controls, api_key=None, lang=lang)
            assert isinstance(narrative, str) and narrative


# ---------------------------------------------------------------------------
# Module 3: Underground (Tunnel/Metro)
# ---------------------------------------------------------------------------

class TestUnderground:
    def test_low_risk_shape(self):
        r = calculate_underground_kinetic_risk(
            ambient_temp=22, geothermal_humidity=55, particulate_matter_pm25=20, gas_co_ppm=5,
        )
        _assert_standard_shape(r)
        assert r["risk_band"] == "LOW"
        assert r["safety_override"] is False

    def test_critical_via_heat(self):
        r = calculate_underground_kinetic_risk(
            ambient_temp=35, geothermal_humidity=95, particulate_matter_pm25=40, gas_co_ppm=8,
        )
        assert r["risk_band"] == "CRITICAL"
        assert r["perceived_temp"] > 42.0
        assert r["safety_override"] is True

    def test_critical_via_co_oel(self):
        r = calculate_underground_kinetic_risk(
            ambient_temp=25, geothermal_humidity=60, particulate_matter_pm25=40, gas_co_ppm=30,
        )
        assert r["gas_exceeds"] is True
        assert r["safety_override"] is True
        assert r["risk_band"] == "CRITICAL"

    def test_critical_via_pm25_oel(self):
        r = calculate_underground_kinetic_risk(
            ambient_temp=25, geothermal_humidity=60, particulate_matter_pm25=300, gas_co_ppm=8,
        )
        assert r["dust_exceeds"] is True
        assert r["safety_override"] is True

    def test_pipeline_into_ai_advisor(self):
        r = calculate_underground_kinetic_risk(
            ambient_temp=30, geothermal_humidity=80, particulate_matter_pm25=90, gas_co_ppm=12,
        )
        controls = get_controls(r)
        assert isinstance(controls, list) and controls
        for lang in ("fr", "en"):
            narrative = generate_narrative(r, controls, api_key=None, lang=lang)
            assert isinstance(narrative, str) and narrative


# ---------------------------------------------------------------------------
# Module 4: High-Rise (Vertical Urban)
# ---------------------------------------------------------------------------

class TestLeeArcFlash:
    """Locks the corrected Ralph Lee constant (5.12e5 cal/cm2). The original
    2.142e3 constant under-reported incident energy ~239-fold."""

    def test_reference_value(self):
        from risk_engine import lee_arc_flash_incident_energy
        ie = lee_arc_flash_incident_energy(0.48, 20, 0.1, 455)
        assert ie == pytest.approx(2.374, rel=0.001)

    def test_constant_is_joules_formula_converted_to_calories(self):
        from risk_engine import LEE_CAL_PER_CM2
        assert LEE_CAL_PER_CM2 == pytest.approx(2.142e6 / 4.184, rel=0.001)

    def test_scales_linearly_with_current_and_time_inverse_square_distance(self):
        from risk_engine import lee_arc_flash_incident_energy as lee
        base = lee(0.48, 20, 0.1, 455)
        assert lee(0.48, 40, 0.1, 455) == pytest.approx(2 * base)
        assert lee(0.48, 20, 0.2, 455) == pytest.approx(2 * base)
        assert lee(0.48, 20, 0.1, 910) == pytest.approx(base / 4)

    def test_rejects_non_positive_inputs(self):
        from risk_engine import lee_arc_flash_incident_energy as lee
        with pytest.raises(ValueError):
            lee(0, 20, 0.1, 455)

    def test_ppe_category_mapping(self):
        from risk_engine import arc_flash_ppe_category
        assert "Category 2" in arc_flash_ppe_category(6.0)
        assert "DANGER" in arc_flash_ppe_category(41.0)


class TestHighRise:
    def test_low_risk_shape(self):
        r = calculate_high_rise_kinetic_risk(ground_wind_speed_knots=8, floor_level=5, crane_load_mass_tons=10)
        _assert_standard_shape(r)
        assert r["risk_band"] == "LOW"
        assert r["safety_override"] is False

    def test_regulatory_profile_changes_real_safety_outcome(self):
        # Same physical wind speed: France's stricter (illustrative) crane
        # suspend threshold triggers a safety override that the harmonized
        # USA default does not - proves the profile genuinely drives the
        # engine's decision, not just a cosmetic label.
        # 14.7 kn at 10 m -> ~28.4 kn at floor 40 (140 m, ASCE B alpha 0.25):
        # above France's 27 kn gate, below the USA default 30 kn gate.
        r_usa = calculate_high_rise_kinetic_risk(14.7, 40, 4)
        r_fr = calculate_high_rise_kinetic_risk(14.7, 40, 4, regulatory_profile=get_regulatory_profile("FRANCE"))
        assert r_usa["safety_override"] is False
        assert r_fr["safety_override"] is True
        assert r_usa["regulatory_country_code"] == "USA"
        assert r_fr["regulatory_country_code"] == "FRANCE"

    def test_high_wind_forces_override(self):
        r = calculate_high_rise_kinetic_risk(ground_wind_speed_knots=25, floor_level=90, crane_load_mass_tons=15)
        assert r["scaled_wind_speed"] > 30.0
        assert r["safety_override"] is True
        assert r["risk_band"] == "CRITICAL"

    def test_light_load_oscillation_escalates_band_without_override(self):
        # Light crane load at moderate scaled wind should push oscillation-driven
        # severity up even while staying under the hard 30-knot override.
        r = calculate_high_rise_kinetic_risk(ground_wind_speed_knots=9, floor_level=40, crane_load_mass_tons=1)
        assert r["scaled_wind_speed"] <= 30.0
        assert r["safety_override"] is False
        assert r["risk_band"] in ("HIGH", "CRITICAL")

    def test_wind_scales_up_with_floor_level(self):
        low = calculate_high_rise_kinetic_risk(ground_wind_speed_knots=15, floor_level=1, crane_load_mass_tons=10)
        high = calculate_high_rise_kinetic_risk(ground_wind_speed_knots=15, floor_level=100, crane_load_mass_tons=10)
        assert high["scaled_wind_speed"] > low["scaled_wind_speed"]

    def test_power_law_matches_published_form(self):
        # V(z) = V10 * (z/10)^alpha ; floor 100 * 3.5 m = 350 m
        from risk_engine import WIND_TERRAIN_EXPONENTS
        r = calculate_high_rise_kinetic_risk(10, 100, 10, terrain="open_country")
        expected = 10 * (350 / 10) ** WIND_TERRAIN_EXPONENTS["open_country"]
        assert r["scaled_wind_speed"] == pytest.approx(round(expected, 1))
        assert r["scaled_wind_speed"] == pytest.approx(17.0, abs=0.05)

    def test_no_longer_exponential_on_supertall_floors(self):
        # Old model: 10 * e^(0.008*150) = 33.2 kn. Power law (open country) ~18.1 kn.
        r = calculate_high_rise_kinetic_risk(10, 150, 10, terrain="open_country")
        assert r["scaled_wind_speed"] < 20.0

    def test_rougher_terrain_amplifies_more_with_height(self):
        open_c = calculate_high_rise_kinetic_risk(10, 60, 10, terrain="open_country")
        urban = calculate_high_rise_kinetic_risk(10, 60, 10, terrain="urban_centre")
        assert urban["scaled_wind_speed"] > open_c["scaled_wind_speed"]

    def test_low_floors_never_reduce_the_10m_reading(self):
        r = calculate_high_rise_kinetic_risk(12, 1, 10)  # 3.5 m < 10 m reference
        assert r["scaled_wind_speed"] == pytest.approx(12.0)

    def test_measured_working_height_wind_overrides_model(self):
        r = calculate_high_rise_kinetic_risk(5, 100, 10, measured_hook_wind_knots=31)
        assert r["scaled_wind_speed"] == 31
        assert r["wind_source"] == "Measured at working height"
        assert r["safety_override"] is True

    def test_unknown_terrain_is_rejected(self):
        with pytest.raises(ValueError):
            calculate_high_rise_kinetic_risk(10, 10, 10, terrain="moon")

    def test_pipeline_into_ai_advisor(self):
        r = calculate_high_rise_kinetic_risk(ground_wind_speed_knots=20, floor_level=150, crane_load_mass_tons=4)
        controls = get_controls(r)
        assert isinstance(controls, list) and controls
        for lang in ("fr", "en"):
            narrative = generate_narrative(r, controls, api_key=None, lang=lang)
            assert isinstance(narrative, str) and narrative


# ---------------------------------------------------------------------------
# Module 5: Data Center (Controlled Critical Environment)
# ---------------------------------------------------------------------------

class TestDataCenter:
    def test_low_risk_shape(self):
        r = calculate_datacenter_kinetic_risk(
            electrical_load_kw=100, hot_aisle_temp=26,
            ceiling_void_confined=False, gas_system_armed=False,
            label_incident_energy_cal=2.0,
        )
        _assert_standard_shape(r)
        assert r["risk_band"] == "LOW"
        assert r["safety_override"] is False

    def test_arc_flash_danger_forces_override(self):
        r = calculate_datacenter_kinetic_risk(
            electrical_load_kw=None, hot_aisle_temp=30,
            ceiling_void_confined=False, gas_system_armed=False,
            label_incident_energy_cal=45.0,
        )
        assert r["arc_flash_danger"] is True
        assert r["safety_override"] is True
        assert r["risk_band"] == "CRITICAL"

    def test_load_kw_never_drives_arc_flash(self):
        small = calculate_datacenter_kinetic_risk(20, 28, False, False, label_incident_energy_cal=6.0)
        huge = calculate_datacenter_kinetic_risk(2000, 28, False, False, label_incident_energy_cal=6.0)
        assert small["arc_flash_energy_cal"] == huge["arc_flash_energy_cal"] == 6.0
        assert small["risk_band"] == huge["risk_band"]

    def test_unknown_incident_energy_requires_study_and_is_never_low(self):
        r = calculate_datacenter_kinetic_risk(400, 26, False, False)
        assert r["arc_flash_energy_cal"] is None
        assert r["arc_flash_study_required"] is True
        assert r["risk_band"] == "HIGH"
        controls = get_controls(r)
        assert any("UNKNOWN" in c for c in controls)

    def test_unknown_incident_energy_with_no_energized_work_is_low(self):
        r = calculate_datacenter_kinetic_risk(400, 26, False, False, energized_work_planned=False)
        assert r["risk_band"] == "LOW"

    def test_lee_path_used_when_fault_data_supplied(self):
        r = calculate_datacenter_kinetic_risk(None, 26, False, False,
                                              voltage_kv=0.48, fault_current_ka=20, clearing_time_s=0.1)
        assert r["arc_flash_source"].startswith("Ralph Lee")
        assert r["arc_flash_energy_cal"] == pytest.approx(2.37, abs=0.01)

    def test_label_value_beats_lee_calculation(self):
        r = calculate_datacenter_kinetic_risk(None, 26, False, False, label_incident_energy_cal=12.0,
                                              voltage_kv=0.48, fault_current_ka=20, clearing_time_s=0.1)
        assert r["arc_flash_energy_cal"] == 12.0
        assert r["arc_flash_source"].startswith("Equipment arc-flash label")

    def test_cold_aisle_setpoint_is_an_input(self):
        r = calculate_datacenter_kinetic_risk(None, 40, False, False, label_incident_energy_cal=2.0,
                                              cold_aisle_temp_c=27.0)
        assert r["thermal_differential"] == 13.0

    def test_thermal_critical_forces_override(self):
        r = calculate_datacenter_kinetic_risk(
            electrical_load_kw=200, hot_aisle_temp=48,
            ceiling_void_confined=False, gas_system_armed=False,
        )
        assert r["safety_override"] is True

    def test_confined_plus_armed_forces_override_even_at_low_load(self):
        r = calculate_datacenter_kinetic_risk(
            electrical_load_kw=150, hot_aisle_temp=28,
            ceiling_void_confined=True, gas_system_armed=True,
        )
        assert r["confined_armed_danger"] is True
        assert r["safety_override"] is True

    def test_confined_alone_without_armed_system_is_not_dangerous(self):
        r = calculate_datacenter_kinetic_risk(
            electrical_load_kw=150, hot_aisle_temp=28,
            ceiling_void_confined=True, gas_system_armed=False,
        )
        assert r["confined_armed_danger"] is False

    def test_thermal_control_reflects_actual_thermal_reading_not_overall_band(self):
        # The "thermal differential elevated" control must be driven by the
        # actual thermal_differential value, not by an overall CRITICAL
        # band caused purely by arc-flash danger.
        r = calculate_datacenter_kinetic_risk(
            electrical_load_kw=None, hot_aisle_temp=30,
            ceiling_void_confined=False, gas_system_armed=False,
            label_incident_energy_cal=45.0,
        )
        assert r["thermal_differential"] < 15.0
        controls = get_controls(r)
        assert not any("thermal differential" in c.lower() for c in controls)

    def test_pipeline_into_ai_advisor(self):
        r = calculate_datacenter_kinetic_risk(
            electrical_load_kw=400, hot_aisle_temp=36,
            ceiling_void_confined=False, gas_system_armed=True,
        )
        controls = get_controls(r)
        assert isinstance(controls, list) and controls
        for lang in ("fr", "en"):
            narrative = generate_narrative(r, controls, api_key=None, lang=lang)
            assert isinstance(narrative, str) and narrative


# ---------------------------------------------------------------------------
# Module 6: Wind Energy (Onshore/Offshore)
# ---------------------------------------------------------------------------

class TestWindEnergy:
    def test_low_wind_onshore_shape(self):
        r = calculate_wind_energy_kinetic_risk(6.0)
        _assert_standard_shape(r)
        assert r["risk_band"] == "LOW"
        assert r["safety_override"] is False

    def test_high_wind_forces_critical_and_override(self):
        r = calculate_wind_energy_kinetic_risk(21.0)
        assert r["risk_band"] == "CRITICAL"
        assert r["safety_override"] is True

    def test_restricted_band_between_thresholds(self):
        r = calculate_wind_energy_kinetic_risk(16.0)
        assert r["risk_band"] == "HIGH"
        assert r["safety_override"] is False

    def test_lightning_30_30_rule_forces_override_even_at_low_wind(self):
        r = calculate_wind_energy_kinetic_risk(5.0, flash_to_bang_sec=12.0)
        assert "STOP WORK" in r["lightning_status"]
        assert r["safety_override"] is True

    def test_lightning_above_30s_does_not_trigger_stop(self):
        r = calculate_wind_energy_kinetic_risk(5.0, flash_to_bang_sec=45.0)
        assert "STOP WORK" not in r["lightning_status"]
        assert r["safety_override"] is False

    def test_offshore_rough_seas_suspend_ctv_and_forces_override(self):
        r = calculate_wind_energy_kinetic_risk(5.0, is_offshore=True, significant_wave_height_m=2.5)
        assert "Suspended" in r["ctv_transfer_status"]
        assert r["safety_override"] is True

    def test_onshore_ignores_sea_state(self):
        r = calculate_wind_energy_kinetic_risk(5.0, is_offshore=False, significant_wave_height_m=5.0)
        assert r["ctv_transfer_status"] == "Not applicable (onshore)"
        assert r["safety_override"] is False

    def test_pipeline_into_ai_advisor(self):
        r = calculate_wind_energy_kinetic_risk(22.0, is_offshore=True, significant_wave_height_m=2.5, flash_to_bang_sec=10)
        controls = get_controls(r)
        assert isinstance(controls, list) and controls
        assert any("SAFETY OVERRIDE" in c for c in controls)
        for lang in ("fr", "en", "ar", "es"):
            narrative = generate_narrative(r, controls, api_key=None, lang=lang)
            assert isinstance(narrative, str) and narrative


# ---------------------------------------------------------------------------
# Module 7: Mining & Quarrying
# ---------------------------------------------------------------------------

class TestMiningQuarrying:
    def test_low_risk_shape(self):
        r = calculate_mining_quarrying_kinetic_risk(
            respirable_silica_ugm3=10, measured_noise_dba=75, noise_exposure_hours=8,
            measured_vibration_aw_ms2=0.2, vibration_exposure_hours=8,
        )
        _assert_standard_shape(r)
        assert r["risk_band"] == "LOW"
        assert r["safety_override"] is False

    def test_silica_over_oel_forces_override(self):
        r = calculate_mining_quarrying_kinetic_risk(
            respirable_silica_ugm3=60, measured_noise_dba=75, noise_exposure_hours=8,
            measured_vibration_aw_ms2=0.2, vibration_exposure_hours=8,
        )
        assert r["silica_exceeds_oel"] is True
        assert r["safety_override"] is True
        assert r["risk_band"] == "CRITICAL"

    def test_silica_action_level_high_band_no_override(self):
        r = calculate_mining_quarrying_kinetic_risk(
            respirable_silica_ugm3=35, measured_noise_dba=75, noise_exposure_hours=8,
            measured_vibration_aw_ms2=0.2, vibration_exposure_hours=8,
        )
        assert r["silica_exceeds_oel"] is False
        assert r["safety_override"] is False
        assert r["risk_band"] == "HIGH"

    def test_vibration_exceeds_limit_forces_override(self):
        r = calculate_mining_quarrying_kinetic_risk(
            respirable_silica_ugm3=10, measured_noise_dba=75, noise_exposure_hours=8,
            measured_vibration_aw_ms2=1.5, vibration_exposure_hours=8,
        )
        assert r["vibration_exceeds_limit"] is True
        assert r["safety_override"] is True

    def test_noise_dose_formula_matches_standard_exchange_rate_math(self):
        # At exactly the 90 dBA criterion for a full 8h shift, dose should be 100%.
        assert noise_dose_percent(90.0, 8.0) == 100.0
        # 3 dB above criterion with a 3 dB exchange rate halves the allowed time.
        assert noise_dose_percent(93.0, 8.0, criterion_dba=90.0, exchange_rate_db=3.0) == 200.0

    def test_whole_body_vibration_a8_normalizes_duration(self):
        # Same instantaneous a_w, shorter exposure -> lower A(8).
        full_day = whole_body_vibration_a8(1.0, 8.0)
        half_day = whole_body_vibration_a8(1.0, 2.0)
        assert half_day < full_day
        assert full_day == 1.0

    def test_pipeline_into_ai_advisor(self):
        r = calculate_mining_quarrying_kinetic_risk(
            respirable_silica_ugm3=60, measured_noise_dba=100, noise_exposure_hours=8,
            measured_vibration_aw_ms2=1.5, vibration_exposure_hours=8,
        )
        controls = get_controls(r)
        assert isinstance(controls, list) and controls
        assert any("SAFETY OVERRIDE" in c for c in controls)
        for lang in ("fr", "en", "ar", "es"):
            narrative = generate_narrative(r, controls, api_key=None, lang=lang)
            assert isinstance(narrative, str) and narrative


# ---------------------------------------------------------------------------
# Module 8: Marine & Port Construction
# ---------------------------------------------------------------------------

class TestMarinePortConstruction:
    def test_low_risk_shape(self):
        r = calculate_marine_port_kinetic_risk(
            current_tide_level_m=2.0, required_min_clearance_m=1.0,
            is_night_operation=False, measured_illuminance_lux=200,
            hardware_years_in_service=1,
        )
        _assert_standard_shape(r)
        assert r["risk_band"] == "LOW"
        assert r["safety_override"] is False

    def test_critical_tide_clearance_forces_override(self):
        r = calculate_marine_port_kinetic_risk(
            current_tide_level_m=1.1, required_min_clearance_m=1.0,
            is_night_operation=False, measured_illuminance_lux=200,
            hardware_years_in_service=1,
        )
        assert r["tide_clearance_margin_m"] <= 0.3
        assert r["safety_override"] is True

    def test_night_amplification_escalates_band(self):
        night_r = calculate_marine_port_kinetic_risk(
            current_tide_level_m=1.7, required_min_clearance_m=1.0,
            is_night_operation=True, measured_illuminance_lux=20,
            hardware_years_in_service=1,
        )
        day_r = calculate_marine_port_kinetic_risk(
            current_tide_level_m=1.7, required_min_clearance_m=1.0,
            is_night_operation=False, measured_illuminance_lux=20,
            hardware_years_in_service=1,
        )
        assert night_r["night_amplified"] is True
        assert day_r["night_amplified"] is False

    def test_adequate_night_lighting_does_not_amplify(self):
        r = calculate_marine_port_kinetic_risk(
            current_tide_level_m=2.0, required_min_clearance_m=1.0,
            is_night_operation=True, measured_illuminance_lux=200,
            hardware_years_in_service=1,
        )
        assert r["night_amplified"] is False

    def test_old_hardware_forces_override_via_low_remaining_capacity(self):
        r = calculate_marine_port_kinetic_risk(
            current_tide_level_m=2.0, required_min_clearance_m=1.0,
            is_night_operation=False, measured_illuminance_lux=200,
            hardware_years_in_service=15, hardware_exposure_class="C5M_marine_splash_zone",
        )
        assert r["hardware_remaining_capacity_pct"] < 70.0
        assert r["safety_override"] is True

    def test_corrosion_derating_never_goes_negative(self):
        assert corroded_capacity_pct(1000, "C5M_marine_splash_zone") == 0.0

    def test_pipeline_into_ai_advisor(self):
        r = calculate_marine_port_kinetic_risk(
            current_tide_level_m=1.1, required_min_clearance_m=1.0,
            is_night_operation=True, measured_illuminance_lux=20,
            hardware_years_in_service=15,
        )
        controls = get_controls(r)
        assert isinstance(controls, list) and controls
        assert any("SAFETY OVERRIDE" in c for c in controls)
        for lang in ("fr", "en", "ar", "es"):
            narrative = generate_narrative(r, controls, api_key=None, lang=lang)
            assert isinstance(narrative, str) and narrative


# ---------------------------------------------------------------------------
# Module 5a: Country-specific regulatory thresholds
# ---------------------------------------------------------------------------

class TestCountryThresholds:
    def test_us_matches_harmonized_defaults(self):
        cfg = get_country_thresholds("USA")
        assert cfg["noise_criterion_dba"] == 90.0
        assert cfg["noise_exchange_rate_db"] == 5.0
        assert cfg["midday_outdoor_work_ban"] is False

    def test_france_uses_stricter_eu_noise_limits(self):
        cfg = get_country_thresholds("FRANCE")
        assert cfg["noise_criterion_dba"] == 85.0
        assert cfg["noise_exchange_rate_db"] == 3.0

    def test_uae_has_midday_ban_flag(self):
        cfg = get_country_thresholds("UAE")
        assert cfg["midday_outdoor_work_ban"] is True

    def test_unknown_country_falls_back_to_harmonized_default(self):
        cfg = get_country_thresholds("ZZ_NOT_REAL")
        assert cfg["country_code"] == "USA"
        assert cfg["noise_criterion_dba"] == 90.0

    def test_noise_formula_accepts_country_specific_parameters(self):
        # Same 87 dBA / 8h reading: France's stricter criterion should
        # report a higher dose than the US's more lenient one.
        us_dose = noise_dose_percent(87.0, 8.0, criterion_dba=90.0, exchange_rate_db=5.0)
        fr_dose = noise_dose_percent(87.0, 8.0, criterion_dba=85.0, exchange_rate_db=3.0)
        assert fr_dose > us_dose

    def test_uae_midday_ban_active_in_season_and_hours(self):
        from datetime import date
        assert is_midday_outdoor_ban_active("UAE", date(2026, 7, 15), 13, 0) is True
        assert is_midday_outdoor_ban_active("UAE", date(2026, 1, 15), 13, 0) is False
        assert is_midday_outdoor_ban_active("USA", date(2026, 7, 15), 13, 0) is False

    def test_heat_stress_method_differs_between_usa_and_france(self):
        usa = get_country_thresholds("USA")
        france = get_country_thresholds("FRANCE")
        assert usa["heat_stress"]["method"] == "ACGIH"
        assert france["heat_stress"]["method"] == "ISO7243"

    def test_crane_wind_shear_thresholds_present_for_all_three(self):
        for code in ("USA", "FRANCE", "UAE"):
            cfg = get_country_thresholds(code)
            assert cfg["wind_shear"]["crane_suspend_knots"] > cfg["wind_shear"]["crane_restrict_knots"]

    def test_ambient_pm25_differs_by_country_with_distinct_averaging_periods(self):
        usa = get_country_thresholds("USA")
        france = get_country_thresholds("FRANCE")
        uae = get_country_thresholds("UAE")
        assert usa["air_quality"]["ambient_averaging_period"] == "24-hour"
        assert france["air_quality"]["ambient_averaging_period"] == "annual"
        assert uae["air_quality"]["ambient_averaging_period"] == "24-hour"

    def test_occupational_oel_stays_harmonized_across_all_three(self):
        # Per the honesty note in regulatory_country_thresholds.py: no
        # country has a distinct published occupational PM2.5/CO OEL, so
        # all three should be identical (not a fabricated difference).
        profiles = [get_country_thresholds(c) for c in ("USA", "FRANCE", "UAE")]
        pm25_oels = {p["air_quality"]["pm25_oel_ugm3"] for p in profiles}
        co_oels = {p["air_quality"]["co_oel_ppm"] for p in profiles}
        assert len(pm25_oels) == 1
        assert len(co_oels) == 1

    def test_resolve_heat_stress_limit_acgih_uses_work_rest_ratio(self):
        usa = get_country_thresholds("USA")
        light_full = resolve_heat_stress_limit(usa, "light", "100/0")
        light_rested = resolve_heat_stress_limit(usa, "light", "25/75")
        assert light_rested["limit"] > light_full["limit"]

    def test_resolve_heat_stress_limit_iso7243_ignores_work_rest_ratio(self):
        france = get_country_thresholds("FRANCE")
        a = resolve_heat_stress_limit(france, "moderate", "100/0")
        b = resolve_heat_stress_limit(france, "moderate", "25/75")
        assert a["limit"] == b["limit"]


# ---------------------------------------------------------------------------
# Module 1 (i18n part 2): translate_narrative honesty guarantees
# ---------------------------------------------------------------------------

class TestTranslateNarrative:
    def test_no_api_key_returns_original_text_unchanged(self):
        original = "Risk level: HIGH."
        result = translate_narrative(original, "ar", api_key=None)
        assert result["text"] == original
        assert result["translated"] is False
        assert result["error_kind"] == "no_api_key"

    def test_unsupported_language_does_not_crash(self):
        result = translate_narrative("test", "zz_not_a_language", api_key="whatever")
        assert result["translated"] is False
        assert result["error_kind"] == "unsupported_language"

    def test_bad_key_fails_gracefully_without_fabricating_translation(self):
        original = "Risk level: HIGH."
        result = translate_narrative(original, "es", api_key="clearly_invalid_key")
        assert result["translated"] is False
        assert result["text"] == original  # never returns a fabricated/garbled "translation"


# ---------------------------------------------------------------------------
# Module 4: Daily briefing + predictive forecasting
# ---------------------------------------------------------------------------

class TestDailyBriefing:
    def test_fallback_template_used_without_api_key(self):
        result = generate_daily_briefing(
            "Test Site", ["Task A", "Task B"], {"temp": 30}, api_key=None, lang="en",
        )
        assert result["source"] == "template"
        assert "Task A" in result["script"] and "Task B" in result["script"]

    def test_fallback_handles_empty_task_list(self):
        result = generate_daily_briefing("Test Site", [], {"temp": 30}, api_key=None, lang="fr")
        assert isinstance(result["script"], str) and result["script"]


class TestPredictiveForecasting:
    def test_no_breach_when_forecast_stays_in_same_band(self):
        current = {"ghi": 500, "uv_index": 5, "ambient_temp": 30, "surface_type": "hybrid_assembly_zone"}
        forecast = [{"ghi": 510, "uv_index": 5, "ambient_temp": 31, "surface_type": "hybrid_assembly_zone", "label": "in 1h"}]
        result = predict_forecast_breach(calculate_solar_albedo_heat_risk, current, forecast)
        assert result["will_breach"] is False
        assert generate_predictive_alert(result, "en") is None

    def test_breach_detected_and_labeled_correctly(self):
        current = {"ghi": 500, "uv_index": 5, "ambient_temp": 30, "surface_type": "hybrid_assembly_zone"}
        forecast = [
            {"ghi": 700, "uv_index": 8, "ambient_temp": 38, "surface_type": "hybrid_assembly_zone", "label": "in 2h"},
            {"ghi": 950, "uv_index": 11, "ambient_temp": 45, "surface_type": "hybrid_assembly_zone", "label": "in 4h"},
        ]
        result = predict_forecast_breach(calculate_solar_albedo_heat_risk, current, forecast)
        assert result["will_breach"] is True
        assert result["breach_label"] == "in 2h"  # first breach point, not the worst one
        for lang in ("fr", "en", "ar", "es"):
            alert = generate_predictive_alert(result, lang)
            assert isinstance(alert, str) and alert

    def test_already_critical_short_circuits_before_checking_forecast(self):
        current = {"ghi": 1200, "uv_index": 12, "ambient_temp": 48, "surface_type": "hybrid_assembly_zone"}
        forecast = [{"ghi": 100, "uv_index": 1, "ambient_temp": 20, "surface_type": "hybrid_assembly_zone", "label": "in 1h"}]
        result = predict_forecast_breach(calculate_solar_albedo_heat_risk, current, forecast)
        assert result["currently_critical"] is True
        assert result["will_breach"] is False

    def test_works_across_a_different_module_signature_unchanged(self):
        # Same generic function, wind energy's completely different kwargs -
        # proves this isn't hardcoded to the solar module's parameter names.
        current = {"hub_height_wind_speed_ms": 6.0}
        forecast = [{"hub_height_wind_speed_ms": 21.0, "label": "in 3h"}]
        result = predict_forecast_breach(calculate_wind_energy_kinetic_risk, current, forecast)
        assert result["will_breach"] is True
        assert result["breach_label"] == "in 3h"


# ---------------------------------------------------------------------------
# Module 5b: API error classification (offline-first support)
# ---------------------------------------------------------------------------

class TestClassifyApiError:
    def test_connection_error_classified_as_network(self):
        import requests
        assert classify_api_error(requests.exceptions.ConnectionError("no route to host")) == "network"

    def test_timeout_classified_as_timeout(self):
        import requests
        assert classify_api_error(requests.exceptions.Timeout("timed out")) == "timeout"

    def test_auth_failure_classified_as_auth(self):
        assert classify_api_error(Exception("401 Unauthorized: invalid x-api-key")) == "auth"

    def test_rate_limit_classified_correctly(self):
        assert classify_api_error(Exception("429 Too Many Requests - rate limit exceeded")) == "rate_limit"

    def test_unknown_error_classified_as_other(self):
        assert classify_api_error(Exception("something completely unexpected")) == "other"


# ---------------------------------------------------------------------------
# Module 3: Universal weather ingestion fallback chain
# ---------------------------------------------------------------------------

class TestUniversalWeatherFeed:
    def test_mock_fallback_has_all_expected_fields(self):
        mock = _mock_universal_weather(24.95, 53.90)
        expected_fields = {
            "temperature_2m", "relative_humidity_2m", "wind_speed_10m_kn",
            "wind_gusts_10m_kn", "uv_index", "pressure_hpa", "fetched_at", "source",
        }
        assert expected_fields.issubset(mock.keys())

    def test_production_never_returns_mock_data(self, monkeypatch):
        monkeypatch.delenv("MAKU_DEMO_MODE", raising=False)
        with patch("data_feeds._fetch_open_meteo_universal", side_effect=Exception("network down")):
            with pytest.raises(DataFeedError):
                fetch_live_weather_universal(2.0, 2.0)

    def test_demo_mode_mock_is_tagged_not_live(self, monkeypatch):
        monkeypatch.setenv("MAKU_DEMO_MODE", "1")
        with patch("data_feeds._fetch_open_meteo_universal", side_effect=Exception("network down")):
            result = fetch_live_weather_universal(3.0, 3.0)
        assert result["is_live"] is False
        assert result["source"].startswith("Mock fallback")

    def test_live_reading_is_tagged_live(self):
        live = {"temperature_2m": 30.0, "relative_humidity_2m": 40.0, "wind_speed_10m_kn": 5.0,
                "wind_gusts_10m_kn": 7.0, "uv_index": 5.0, "pressure_hpa": 1010.0,
                "fetched_at": "now", "source": "Open-Meteo /v1/forecast", "is_live": True}
        with patch("data_feeds._fetch_open_meteo_universal", return_value=live):
            assert fetch_live_weather_universal(4.0, 4.0)["is_live"] is True

    def test_failures_are_not_cached(self, monkeypatch):
        """A transient outage must not be frozen into the cache: the very
        next call after recovery returns live data."""
        monkeypatch.delenv("MAKU_DEMO_MODE", raising=False)
        live = {"temperature_2m": 31.0, "relative_humidity_2m": 40.0, "wind_speed_10m_kn": 5.0,
                "wind_gusts_10m_kn": 7.0, "uv_index": 5.0, "pressure_hpa": 1010.0,
                "fetched_at": "now", "source": "Open-Meteo /v1/forecast", "is_live": True}
        with patch("data_feeds._fetch_open_meteo_universal", side_effect=Exception("down")):
            with pytest.raises(DataFeedError):
                fetch_live_weather_universal(5.0, 5.0)
        with patch("data_feeds._fetch_open_meteo_universal", return_value=live):
            assert fetch_live_weather_universal(5.0, 5.0)["temperature_2m"] == 31.0


class TestDataProvenance:
    def test_air_quality_raises_in_production(self, monkeypatch):
        from data_feeds import fetch_air_quality_live
        monkeypatch.delenv("MAKU_DEMO_MODE", raising=False)
        with patch("data_feeds.requests.get", side_effect=Exception("down")):
            with pytest.raises(DataFeedError):
                fetch_air_quality_live(6.0, 6.0)

    def test_air_quality_demo_mock_is_not_live(self, monkeypatch):
        from data_feeds import fetch_air_quality_live
        monkeypatch.setenv("MAKU_DEMO_MODE", "1")
        with patch("data_feeds.requests.get", side_effect=Exception("down")):
            assert fetch_air_quality_live(7.0, 7.0)["is_live"] is False

    def test_simulators_refuse_to_run_in_production(self, monkeypatch):
        from data_feeds import simulate_tunnel_telemetry, simulate_crane_telemetry, simulate_datacenter_telemetry
        monkeypatch.delenv("MAKU_DEMO_MODE", raising=False)
        for fn in (simulate_tunnel_telemetry, lambda: simulate_crane_telemetry(10), simulate_datacenter_telemetry):
            with pytest.raises(DataFeedError):
                fn()

    def test_simulators_in_demo_mode_are_tagged_not_live(self, monkeypatch):
        import data_feeds
        from data_feeds import simulate_datacenter_telemetry
        monkeypatch.setenv("MAKU_DEMO_MODE", "1")
        monkeypatch.setattr(data_feeds, "SIM_DROPOUT_PROB", 0.0)
        assert simulate_datacenter_telemetry()["is_live"] is False

    def test_feed_errors_do_not_leak_technical_detail(self, monkeypatch):
        from data_feeds import fetch_air_quality_live
        monkeypatch.delenv("MAKU_DEMO_MODE", raising=False)
        with patch("data_feeds.requests.get", side_effect=Exception("https://secret.internal/?key=abc")):
            with pytest.raises(DataFeedError) as info:
                fetch_air_quality_live(8.0, 8.0)
        assert "secret" not in str(info.value)

    def test_provenance_helper(self):
        from data_feeds import combine_provenance
        assert combine_provenance([None]) == "MANUAL"
        assert combine_provenance([{"is_live": True}]) == "LIVE"
        assert combine_provenance([{"is_live": True}, {"is_live": False}]) == "SIMULATED"

    def test_simulated_assessment_is_logged_as_simulated(self, tmp_path, monkeypatch):
        monkeypatch.setattr("analytics.DB_PATH", str(tmp_path / "prov.db"))
        st.session_state.clear()
        r = calculate_solar_albedo_heat_risk(950, 9, 42, "silicon_pv_panels")
        r["data_provenance"] = "SIMULATED"
        log_assessment(st, r)
        df = get_log_dataframe(st)
        assert df.iloc[0]["data_provenance"] == "SIMULATED"

    def test_raises_when_mock_fallback_disabled_and_all_providers_fail(self):
        with patch("data_feeds._fetch_open_meteo_universal", side_effect=Exception("simulated network failure")):
            with pytest.raises(DataFeedError):
                fetch_live_weather_universal(1.0, 1.0, allow_mock_fallback=False)


# ---------------------------------------------------------------------------
# Cross-module: every module registered in ai_advisor.CONTROLS_MAP
# ---------------------------------------------------------------------------

def test_all_nine_modules_registered_in_controls_map():
    # 8 kinetic-risk modules + the ISO 7243/ACGIH Occupational Heat Stress
    # module added by the HSE audit's Heat-Stress Upgrade corrective action.
    expected_modules = {
        "Solar (Desert)",
        "Offshore (Marine)",
        "Underground (Tunnel/Metro)",
        "High-Rise (Vertical Urban)",
        "Data Center (Controlled Critical Environment)",
        "Wind Energy (Onshore/Offshore)",
        "Mining & Quarrying",
        "Marine & Port Construction",
        "Occupational Heat Stress (ISO 7243 / ACGIH TLV)",
    }
    assert expected_modules == set(CONTROLS_MAP.keys())


# ---------------------------------------------------------------------------
# Regulatory references & bibliography
# ---------------------------------------------------------------------------

class TestRegulatoryReferences:
    def test_every_controls_map_module_has_references(self):
        # Every module ai_advisor knows about must have a citation list -
        # a silently-empty references section would be a regression.
        for module in CONTROLS_MAP.keys():
            refs = get_references(module)
            assert len(refs) >= 3, f"{module} has too few regulatory references"

    def test_reference_entries_have_required_fields(self):
        for module, refs in REGULATORY_REFERENCES.items():
            for ref in refs:
                assert ref.get("region")
                assert ref.get("body")
                assert ref.get("doc")
                # Every reference must be a citation (name + optional link),
                # never a large text blob - this is a proxy check against
                # accidentally pasting reproduced regulation/book text in.
                assert len(ref["doc"]) < 300

    def test_unknown_module_returns_empty_list_not_error(self):
        assert get_references("Not A Real Module") == []

    def test_further_reading_cites_brauer_by_name_only(self):
        biblio = get_further_reading()
        authors = [entry["author"] for entry in biblio]
        assert "Roger L. Brauer" in authors
        brauer_entry = next(e for e in biblio if e["author"] == "Roger L. Brauer")
        # Citation only (title/publisher/short note) - not book content.
        assert len(brauer_entry.get("note", "")) < 300

    def test_ai_advisor_wrapper_functions_match_underlying_module(self):
        result = calculate_solar_albedo_heat_risk(500, 5, 30, "pure_desert_sand")
        assert get_regulatory_references(result) == get_references(result["module"])
        assert get_bibliography() == get_further_reading()

    def test_narrative_regulatory_basis_only_names_cited_bodies(self):
        # Regression test: the AI narrative's "regulatory basis" line must be
        # built from the same verified reference list, never a separate
        # hardcoded/unverified list (this caught a real bug where an
        # unverified "Bauer temporary-works principles" claim had been
        # hardcoded directly into the narrative generator).
        result = calculate_underground_kinetic_risk(30, 85, 100, 15)
        controls = get_controls(result)
        narrative = generate_narrative(result, controls, api_key=None, lang="fr")
        cited_bodies = {ref["body"] for ref in get_references(result["module"])}
        assert cited_bodies, "expected at least one cited body for this module"
        assert any(body in narrative for body in cited_bodies)
        assert "Bauer" not in narrative


# ---------------------------------------------------------------------------
# PDF report generation
# ---------------------------------------------------------------------------

class TestPdfReport:
    def test_pdf_is_valid_for_every_module(self):
        cases = [
            calculate_solar_albedo_heat_risk(950, 9, 42, "silicon_pv_panels"),
            calculate_marine_humidex_risk(33, 92, 15),
            calculate_underground_kinetic_risk(30, 80, 90, 12),
            calculate_high_rise_kinetic_risk(20, 150, 4),
            calculate_datacenter_kinetic_risk(400, 36, False, True),
        ]
        for result in cases:
            controls = get_controls(result)
            narrative = generate_narrative(result, controls, api_key=None, lang="fr")
            refs = get_regulatory_references(result)
            biblio = get_bibliography()
            pdf_bytes = _build_report_pdf(result, narrative, controls, refs, biblio, "2026-01-01 00:00 UTC", "fr")
            assert isinstance(pdf_bytes, bytes)
            assert pdf_bytes[:5] == b"%PDF-", f"invalid PDF header for {result['module']}"
            assert len(pdf_bytes) > 1000, f"suspiciously small PDF for {result['module']}"

    def test_pdf_handles_empty_result_gracefully(self):
        # Dashboard report before any assessment has been run - result/
        # narrative/controls/references can all be empty. Must not crash.
        pdf_bytes = _build_report_pdf({}, "", [], [], get_bibliography(), "2026-01-01 00:00 UTC", "en")
        assert pdf_bytes[:5] == b"%PDF-"

    def test_pdf_strips_unencodable_characters_without_crashing(self):
        # fpdf2's core font can't encode emoji/non-Latin-1 characters -
        # _pdf_safe must strip them rather than let the PDF build crash.
        result = {"module": "Solar (Desert)", "risk_band": "CRITICAL", "primary_hazard": "test"}
        controls = ["🚨 emoji-prefixed control that must not crash PDF generation"]
        pdf_bytes = _build_report_pdf(result, "narrative with emoji 🔥", controls, [], [], "2026-01-01 00:00 UTC", "en")
        assert pdf_bytes[:5] == b"%PDF-"


# ---------------------------------------------------------------------------
# Live API request construction (mocked - no real network call)
# ---------------------------------------------------------------------------

class TestGenerateNarrativeRequest:
    """Verifies the actual request built for the Anthropic API - the source
    of the original bug where the prompt instructed the model to invoke
    unverified 'Roger Bauer... principles'. These tests inspect the real
    request payload (via mocking requests.post) rather than just the
    offline fallback text, since that's where the bug actually lived."""

    def _mock_response(self, text="mock narrative"):
        mock_resp = MagicMock()
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json.return_value = {"content": [{"type": "text", "text": text}]}
        return mock_resp

    def test_prompt_never_mentions_bauer_or_brauer(self):
        result = calculate_underground_kinetic_risk(30, 85, 100, 15)
        controls = get_controls(result)
        with patch("ai_advisor.requests.post") as mock_post:
            mock_post.return_value = self._mock_response()
            generate_narrative(result, controls, api_key="fake-key-for-test", lang="fr")
            sent_json = mock_post.call_args.kwargs["json"]
            prompt_text = sent_json["messages"][0]["content"]
            assert "Bauer" not in prompt_text
            assert "Brauer" not in prompt_text
            assert "invent" in prompt_text.lower()  # anti-fabrication instruction present

    def test_web_search_tool_absent_by_default(self):
        result = calculate_solar_albedo_heat_risk(500, 5, 30, "pure_desert_sand")
        controls = get_controls(result)
        with patch("ai_advisor.requests.post") as mock_post:
            mock_post.return_value = self._mock_response()
            generate_narrative(result, controls, api_key="fake-key", lang="en", enable_web_search=False)
            sent_json = mock_post.call_args.kwargs["json"]
            assert "tools" not in sent_json

    def test_web_search_tool_present_when_enabled(self):
        result = calculate_solar_albedo_heat_risk(500, 5, 30, "pure_desert_sand")
        controls = get_controls(result)
        with patch("ai_advisor.requests.post") as mock_post:
            mock_post.return_value = self._mock_response()
            generate_narrative(result, controls, api_key="fake-key", lang="en", enable_web_search=True)
            sent_json = mock_post.call_args.kwargs["json"]
            assert "tools" in sent_json
            assert sent_json["tools"][0]["type"] == "web_search_20250305"

    def test_prompt_includes_verified_references_for_module(self):
        result = calculate_datacenter_kinetic_risk(None, 30, False, False, label_incident_energy_cal=45.0)
        controls = get_controls(result)
        expected_bodies = {ref["body"] for ref in get_references(result["module"])}
        with patch("ai_advisor.requests.post") as mock_post:
            mock_post.return_value = self._mock_response()
            generate_narrative(result, controls, api_key="fake-key", lang="en")
            sent_json = mock_post.call_args.kwargs["json"]
            prompt_text = sent_json["messages"][0]["content"]
            assert any(body in prompt_text for body in expected_bodies)

    def test_no_api_key_never_calls_the_network(self):
        result = calculate_high_rise_kinetic_risk(15, 40, 8)
        controls = get_controls(result)
        with patch("ai_advisor.requests.post") as mock_post:
            narrative = generate_narrative(result, controls, api_key="", lang="fr", enable_web_search=True)
            mock_post.assert_not_called()
            assert isinstance(narrative, str) and narrative


# ---------------------------------------------------------------------------
# Assessment log & monthly Excel export (analytics.py)
# ---------------------------------------------------------------------------

class TestAnalyticsLog:
    def setup_method(self):
        st.session_state.clear()

    def test_log_assessment_appends_row(self):
        r = calculate_solar_albedo_heat_risk(950, 9, 42, "silicon_pv_panels")
        log_assessment(st, r)
        df = get_log_dataframe(st)
        assert len(df) == 1
        assert df.iloc[0]["module"] == "Solar (Desert)"
        assert list(df.columns) == LOG_COLUMNS

    def test_log_accumulates_across_multiple_calls(self):
        log_assessment(st, calculate_solar_albedo_heat_risk(950, 9, 42, "silicon_pv_panels"))
        log_assessment(st, calculate_high_rise_kinetic_risk(25, 90, 15))
        df = get_log_dataframe(st)
        assert len(df) == 2

    def test_empty_log_returns_empty_dataframe_with_correct_columns(self):
        df = get_log_dataframe(st)
        assert df.empty
        assert list(df.columns) == LOG_COLUMNS

    def test_key_metric_extracted_per_module(self):
        r_solar = calculate_solar_albedo_heat_risk(950, 9, 42, "silicon_pv_panels")
        log_assessment(st, r_solar)
        r_dc = calculate_datacenter_kinetic_risk(None, 30, False, False, label_incident_energy_cal=45.0)
        log_assessment(st, r_dc)
        df = get_log_dataframe(st)
        solar_row = df[df["module"] == "Solar (Desert)"].iloc[0]
        dc_row = df[df["module"] == "Data Center (Controlled Critical Environment)"].iloc[0]
        assert solar_row["key_metric"] == r_solar["perceived_temp"]
        assert dc_row["key_metric"] == r_dc["arc_flash_energy_cal"]

    def test_safety_override_recorded_as_bool(self):
        r = calculate_underground_kinetic_risk(35, 95, 40, 8)  # forces override
        log_assessment(st, r)
        df = get_log_dataframe(st)
        assert bool(df.iloc[0]["safety_override"]) is True


class TestAnalyticsCsvMergeRoundTrip:
    def setup_method(self):
        st.session_state.clear()

    def test_download_then_merge_in_new_session_recovers_data(self):
        import io
        # "Session 1": log something, simulate downloading the CSV
        log_assessment(st, calculate_solar_albedo_heat_risk(950, 9, 42, "silicon_pv_panels"))
        df1 = get_log_dataframe(st)
        csv_bytes = df1.to_csv(index=False).encode("utf-8")

        # "Session 2": fresh session_state, log something new, merge the old CSV back in
        st.session_state.clear()
        log_assessment(st, calculate_high_rise_kinetic_risk(25, 90, 15))
        added = merge_uploaded_csv(st, io.BytesIO(csv_bytes))
        assert added == 1
        df2 = get_log_dataframe(st)
        assert len(df2) == 2
        assert set(df2["module"]) == {"Solar (Desert)", "High-Rise (Vertical Urban)"}

    def test_merging_same_file_twice_does_not_duplicate(self):
        import io
        log_assessment(st, calculate_solar_albedo_heat_risk(950, 9, 42, "silicon_pv_panels"))
        df1 = get_log_dataframe(st)
        csv_bytes = df1.to_csv(index=False).encode("utf-8")

        merge_uploaded_csv(st, io.BytesIO(csv_bytes))
        added_again = merge_uploaded_csv(st, io.BytesIO(csv_bytes))
        assert added_again == 0

    def test_merge_rejects_csv_missing_expected_columns(self):
        import io
        bad_csv = io.BytesIO(b"not,the,right,columns\n1,2,3,4\n")
        with pytest.raises(ValueError):
            merge_uploaded_csv(st, bad_csv)


class TestMonthlySummaryAndExcel:
    def setup_method(self):
        st.session_state.clear()

    def test_monthly_summary_on_empty_log(self):
        df = get_log_dataframe(st)
        summary = monthly_summary(df)
        assert summary.empty
        assert list(summary.columns) == ["month", "module", "assessments", "safety_overrides", "avg_key_metric"]

    def test_monthly_summary_aggregates_by_module(self):
        log_assessment(st, calculate_solar_albedo_heat_risk(950, 9, 42, "silicon_pv_panels"))
        log_assessment(st, calculate_solar_albedo_heat_risk(300, 3, 24, "pure_desert_sand"))
        log_assessment(st, calculate_high_rise_kinetic_risk(25, 90, 15))
        df = get_log_dataframe(st)
        summary = monthly_summary(df)
        solar_row = summary[summary["module"] == "Solar (Desert)"].iloc[0]
        assert solar_row["assessments"] == 2

    def test_build_monthly_excel_is_valid_xlsx_with_three_sheets(self):
        from openpyxl import load_workbook
        import io as io_mod

        log_assessment(st, calculate_solar_albedo_heat_risk(950, 9, 42, "silicon_pv_panels"))
        log_assessment(st, calculate_high_rise_kinetic_risk(25, 90, 15))
        df = get_log_dataframe(st)

        xlsx_bytes = build_monthly_excel(df)
        assert isinstance(xlsx_bytes, bytes)
        assert xlsx_bytes[:2] == b"PK"  # xlsx is a zip archive

        wb = load_workbook(io_mod.BytesIO(xlsx_bytes))
        assert wb.sheetnames == ["Raw Log", "Monthly Summary", "Trend Chart"]
        assert wb["Raw Log"].max_row == 3  # header + 2 rows
        assert len(wb["Trend Chart"]._charts) == 1  # a real embedded chart, not just data

    def test_build_monthly_excel_handles_empty_log_gracefully(self):
        df = get_log_dataframe(st)
        xlsx_bytes = build_monthly_excel(df)
        assert xlsx_bytes[:2] == b"PK"

    def test_excel_export_has_no_timezone_aware_datetime_error(self):
        # Regression test: pandas raises ValueError writing tz-aware
        # datetimes to Excel - build_monthly_excel must strip tz info first.
        log_assessment(st, calculate_solar_albedo_heat_risk(950, 9, 42, "silicon_pv_panels"))
        df = get_log_dataframe(st)
        assert df["timestamp"].dt.tz is not None  # confirm the input IS tz-aware
        build_monthly_excel(df)  # must not raise


# ---------------------------------------------------------------------------
# Meteorology forecast (data_feeds.py) - mocked, no real network call
# ---------------------------------------------------------------------------

class TestMeteorologyForecast:
    def _mock_daily_response(self, fields: dict):
        mock_resp = MagicMock()
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json.return_value = {"daily": fields}
        return mock_resp

    def test_solar_forecast_returns_expected_shape(self):
        fetch_solar_forecast.clear()
        fields = {
            "time": ["2026-01-01", "2026-01-02"],
            "temperature_2m_max": [40.0, 41.0],
            "uv_index_max": [9.0, 9.5],
            "shortwave_radiation_sum": [22.0, 23.0],
        }
        with patch("data_feeds.requests.get", return_value=self._mock_daily_response(fields)):
            result = fetch_solar_forecast(days=2)
        assert result["dates"] == ["2026-01-01", "2026-01-02"]
        assert result["temperature_2m_max"] == [40.0, 41.0]
        assert "source" in result

    def test_offshore_forecast_returns_expected_shape(self):
        fetch_offshore_forecast.clear()
        fields = {
            "time": ["2026-01-01", "2026-01-02"],
            "temperature_2m_max": [30.0, 31.0],
            "wind_speed_10m_max": [15.0, 22.0],
        }
        with patch("data_feeds.requests.get", return_value=self._mock_daily_response(fields)):
            result = fetch_offshore_forecast(days=2)
        assert result["wind_speed_10m_max_kn"] == [15.0, 22.0]

    def test_forecast_network_failure_raises_datafeederror(self):
        fetch_solar_forecast.clear()
        with patch("data_feeds.requests.get", side_effect=ConnectionError("network down")):
            with pytest.raises(DataFeedError):
                fetch_solar_forecast(days=2)

    def test_forecast_days_param_is_clamped_to_open_meteo_limits(self):
        fetch_solar_forecast.clear()
        fields = {"time": ["2026-01-01"], "temperature_2m_max": [40.0], "uv_index_max": [9.0], "shortwave_radiation_sum": [22.0]}
        with patch("data_feeds.requests.get", return_value=self._mock_daily_response(fields)) as mock_get:
            fetch_solar_forecast(days=999)  # way over the limit
            sent_params = mock_get.call_args.kwargs["params"]
            assert sent_params["forecast_days"] <= 16


# ---------------------------------------------------------------------------
# Production-MVP audit (Phase 1/2): authentication, audit trail, org
# hierarchy, regulatory threshold badges, HSE disclaimer, AI config
# externalization. These exercise the pure-logic layer of each feature
# directly rather than rendering full Streamlit pages (matching this
# suite's existing convention of testing engine/logic functions, not UI
# widgets) - the actual page wiring was verified end-to-end via AppTest
# during development.
# ---------------------------------------------------------------------------

class TestAuthCredentialResolution:
    """auth.py's fail-closed credential resolution - the CRITICAL security
    finding this audit fixed (a hardcoded admin/Maku2026! fallback) never
    regresses: with nothing configured, _configured_users() must return
    {}, never a default account."""

    def setup_method(self):
        st.session_state.clear()

    def test_no_configuration_anywhere_returns_empty_fail_closed(self, monkeypatch):
        monkeypatch.delenv("MAKU_AUTH_USERNAME", raising=False)
        monkeypatch.delenv("MAKU_AUTH_PASSWORD", raising=False)
        monkeypatch.delenv("MAKU_AUTH_USERS", raising=False)
        monkeypatch.setattr(auth.st, "secrets", {})
        assert auth._configured_users() == {}

    def test_secrets_users_table_takes_priority(self, monkeypatch):
        monkeypatch.setattr(auth.st, "secrets", {
            "auth": {"users": {"alice": "pw1", "bob": "pw2"}, "username": "carol", "password": "pw3"},
        })
        monkeypatch.setenv("MAKU_AUTH_USERNAME", "dave")
        monkeypatch.setenv("MAKU_AUTH_PASSWORD", "pw4")
        users = auth._configured_users()
        assert users == {"alice": "pw1", "bob": "pw2"}

    def test_secrets_single_account_used_when_no_users_table(self, monkeypatch):
        monkeypatch.setattr(auth.st, "secrets", {"auth": {"username": "carol", "password": "pw3"}})
        assert auth._configured_users() == {"carol": "pw3"}

    def test_env_users_json_used_when_no_secrets(self, monkeypatch):
        monkeypatch.setattr(auth.st, "secrets", {})
        monkeypatch.setenv("MAKU_AUTH_USERS", '{"eve": "pw5"}')
        assert auth._configured_users() == {"eve": "pw5"}

    def test_env_single_account_is_last_resort(self, monkeypatch):
        monkeypatch.setattr(auth.st, "secrets", {})
        monkeypatch.delenv("MAKU_AUTH_USERS", raising=False)
        monkeypatch.setenv("MAKU_AUTH_USERNAME", "frank")
        monkeypatch.setenv("MAKU_AUTH_PASSWORD", "pw6")
        assert auth._configured_users() == {"frank": "pw6"}

    def test_no_hardcoded_admin_fallback_exists(self, monkeypatch):
        """Regression test for the exact CRITICAL finding this audit fixed:
        an "admin"/"Maku2026!" hardcoded fallback must never be
        reachable, under any configuration state."""
        monkeypatch.delenv("MAKU_AUTH_USERNAME", raising=False)
        monkeypatch.delenv("MAKU_AUTH_PASSWORD", raising=False)
        monkeypatch.delenv("MAKU_AUTH_USERS", raising=False)
        monkeypatch.setattr(auth.st, "secrets", {})
        assert not auth._verify_credentials("admin", "Maku2026!")
        assert auth._configured_users().get("admin") is None


class TestAuthPasswordMatching:
    def test_plaintext_credentials_are_rejected(self):
        assert not auth._password_matches("correct-horse", "correct-horse")

    def test_sha256_credentials_are_rejected(self):
        import hashlib
        digest = hashlib.sha256(b"my-secret").hexdigest()
        assert not auth._password_matches(f"sha256:{digest}", "my-secret")

    def test_unknown_username_runs_decoy_comparison_and_fails(self, monkeypatch):
        monkeypatch.setattr(auth.st, "secrets", {"auth": {"users": {"alice": auth.hash_password("pw1-Long-enough")}}})
        assert not auth._verify_credentials("nobody", "anything")

    def test_hashed_password_matches_correct_plaintext(self):
        configured = auth.hash_password("my-secret")
        assert configured.startswith("argon2:$argon2id$")
        assert auth._password_matches(configured, "my-secret")
        assert not auth._password_matches(configured, "not-my-secret")

    def test_legacy_bcrypt_value_still_matches(self):
        import bcrypt
        configured = "bcrypt:" + bcrypt.hashpw(b"my-secret", bcrypt.gensalt(4)).decode()
        assert auth._password_matches(configured, "my-secret")
        assert not auth._password_matches(configured, "not-my-secret")

    def test_hash_password_produces_a_different_hash_each_time(self):
        assert auth.hash_password("same-password") != auth.hash_password("same-password")

    def test_malformed_bcrypt_hash_fails_closed(self):
        assert not auth._password_matches("bcrypt:not-a-real-hash", "anything")

    def test_credential_format_classification(self):
        assert auth._credential_format(auth.hash_password("x")) == "argon2"
        assert auth._credential_format("bcrypt:$2b$12$abc") == "bcrypt"
        assert auth._credential_format("sha256:" + "a" * 64) == "sha256"
        assert auth._credential_format("plain-value") == "plaintext"

    def test_bootstrap_bcrypt_login_sets_admin_role(self, monkeypatch, tmp_path):
        monkeypatch.setattr("analytics.DB_PATH", str(tmp_path / "auth.db"))
        st.session_state.clear()
        monkeypatch.setattr(auth.st, "secrets", {"auth": {"users": {"alice": auth.hash_password("s3cret!")}}})
        assert auth._verify_credentials("alice", "s3cret!")
        assert st.session_state["_auth_role"] == "admin"

    def test_bootstrap_plaintext_login_is_refused(self, monkeypatch, tmp_path):
        monkeypatch.setattr("analytics.DB_PATH", str(tmp_path / "auth.db"))
        st.session_state.clear()
        monkeypatch.setattr(auth.st, "secrets", {"auth": {"users": {"carol": "plaintext-pw"}}})
        assert not auth._verify_credentials("carol", "plaintext-pw")

    def test_database_account_login(self, monkeypatch, tmp_path):
        import accounts
        monkeypatch.setattr("analytics.DB_PATH", str(tmp_path / "auth.db"))
        monkeypatch.setattr(auth.st, "secrets", {})
        st.session_state.clear()
        accounts.create_user("site.lead", "Correct-Horse-9", role="supervisor")
        assert auth._verify_credentials("site.lead", "Correct-Horse-9")
        assert st.session_state["_auth_role"] == "supervisor"
        assert not auth._verify_credentials("site.lead", "wrong-password")


class TestAuthSessionExpiry:
    def setup_method(self):
        st.session_state.clear()

    def test_session_not_expired_when_never_logged_in(self):
        assert auth._session_expired() is False

    def test_session_expires_after_timeout(self):
        import time
        st.session_state["_auth_login_at"] = time.time() - (auth.SESSION_TIMEOUT_MINUTES * 60 + 1)
        assert auth._session_expired() is True

    def test_session_not_expired_within_timeout(self):
        import time
        st.session_state["_auth_login_at"] = time.time()
        assert auth._session_expired() is False


class TestServerSideLockout:
    @pytest.fixture(autouse=True)
    def _db(self, tmp_path, monkeypatch):
        monkeypatch.setattr("analytics.DB_PATH", str(tmp_path / "lockout.db"))
        st.session_state.clear()

    def test_locks_after_max_failures_per_user(self):
        import accounts
        now = 1_000_000.0
        for i in range(accounts.MAX_FAILED_PER_USER - 1):
            accounts.record_login_attempt("bob", "10.0.0.1", False, now=now + i)
        assert accounts.lockout_status("bob", "10.0.0.1", now=now + 10)[0] is False
        accounts.record_login_attempt("bob", "10.0.0.1", False, now=now + 5)
        locked, retry = accounts.lockout_status("bob", "10.0.0.9", now=now + 10)
        assert locked is True and retry > 0

    def test_lock_survives_session_reset_and_new_device(self):
        """The whole point of moving lockout to the database: clearing the
        browser session (refresh, new tab, new device) does not unlock."""
        import accounts
        now = 2_000_000.0
        for i in range(accounts.MAX_FAILED_PER_USER):
            accounts.record_login_attempt("eve", "10.0.0.2", False, now=now + i)
        st.session_state.clear()
        assert accounts.lockout_status("eve", "203.0.113.7", now=now + 30)[0] is True

    def test_lock_expires_after_lockout_period(self):
        import accounts
        now = 3_000_000.0
        for i in range(accounts.MAX_FAILED_PER_USER):
            accounts.record_login_attempt("ann", None, False, now=now + i)
        assert accounts.lockout_status("ann", None, now=now + accounts.LOCKOUT_SECONDS + 10)[0] is False

    def test_per_ip_lock_catches_username_spraying(self):
        import accounts
        now = 4_000_000.0
        for i in range(accounts.MAX_FAILED_PER_IP):
            accounts.record_login_attempt(f"user{i}", "198.51.100.4", False, now=now + i)
        assert accounts.lockout_status("someone-new", "198.51.100.4", now=now + 30)[0] is True
        assert accounts.lockout_status("someone-new", "198.51.100.5", now=now + 30)[0] is False

    def test_success_clears_failure_streak(self):
        import accounts
        now = 5_000_000.0
        for i in range(accounts.MAX_FAILED_PER_USER - 1):
            accounts.record_login_attempt("dan", "10.0.0.3", False, now=now + i)
        accounts.record_login_attempt("dan", "10.0.0.3", True, now=now + 6)
        accounts.record_login_attempt("dan", "10.0.0.3", False, now=now + 7)
        assert accounts.lockout_status("dan", "10.0.0.3", now=now + 8)[0] is False


class TestPrivacyAndAccountDeletion:
    @pytest.fixture(autouse=True)
    def _db(self, tmp_path, monkeypatch):
        monkeypatch.setattr("analytics.DB_PATH", str(tmp_path / "privacy.db"))
        st.session_state.clear()

    def test_consent_defaults_to_unanswered_and_is_recorded(self):
        import accounts
        accounts.create_user("worker.one", "Strong-Pass-123")
        assert accounts.get_consents("worker.one") == {"ai_processing": None, "location": None}
        accounts.set_consent("worker.one", "ai_processing", False)
        accounts.set_consent("worker.one", "location", True)
        assert accounts.get_consents("worker.one") == {"ai_processing": False, "location": True}
        assert accounts.has_consent("worker.one", "ai_processing") is False

    def test_policy_version_change_requires_fresh_consent(self, monkeypatch):
        import accounts
        accounts.set_consent("worker.two", "ai_processing", True)
        monkeypatch.setattr(accounts, "PRIVACY_POLICY_VERSION", "2099-01")
        assert accounts.get_consents("worker.two")["ai_processing"] is None

    def test_weak_passwords_rejected(self):
        import accounts
        with pytest.raises(accounts.AccountError):
            accounts.create_user("weak.user", "short")

    def test_export_contains_account_consents_and_assessments(self):
        import json
        import accounts
        accounts.create_user("export.me", "Strong-Pass-123")
        accounts.set_consent("export.me", "location", True)
        st.session_state["_auth_username"] = "export.me"
        log_assessment(st, calculate_solar_albedo_heat_risk(950, 9, 42, "silicon_pv_panels"))
        data = json.loads(accounts.export_user_data("export.me"))
        assert data["account"]["role"] == "supervisor"
        assert data["consents"][0]["purpose"] == "location"
        assert len(data["assessments"]) == 1
        assert "password_hash" not in json.dumps(data)

    def test_delete_requires_correct_password(self):
        import accounts
        accounts.create_user("keep.me", "Strong-Pass-123")
        with pytest.raises(accounts.AccountError):
            accounts.delete_account("keep.me", "wrong-password")
        assert accounts.get_user("keep.me") is not None

    def test_delete_removes_personal_data_and_leaves_receipt(self):
        import accounts
        import analytics as _analytics
        accounts.create_user("leaving.user", "Strong-Pass-123")
        accounts.set_consent("leaving.user", "ai_processing", True)
        accounts.record_login_attempt("leaving.user", "10.1.1.1", False)
        st.session_state["_auth_username"] = "leaving.user"
        log_assessment(st, calculate_solar_albedo_heat_risk(950, 9, 42, "silicon_pv_panels"))

        counts = accounts.delete_account("leaving.user", "Strong-Pass-123")
        assert counts["users"] == 1 and counts["assessment_log"] == 1 and counts["user_consents"] == 1

        assert accounts.get_user("leaving.user") is None
        assert accounts.get_consents("leaving.user") == {"ai_processing": None, "location": None}
        with _analytics._get_connection() as conn:
            assert conn.execute("SELECT COUNT(*) FROM assessment_log WHERE username = ?",
                                ("leaving.user",)).fetchone()[0] == 0
            receipt = conn.execute("SELECT username_sha256, requested_via FROM account_deletions").fetchone()
        assert receipt[0] == accounts._sha256("leaving.user") and receipt[1] == "in_app"
        audit = get_audit_log_dataframe()
        assert (audit["event_type"] == "ACCOUNT_DELETED").any()
        assert not (audit["actor"] == "leaving.user").iloc[:1].any()  # deletion event is pseudonymised
        assert verify_audit_log_integrity()["ok"] is True

    def test_deployment_accounts_cannot_self_delete(self):
        import accounts
        with pytest.raises(accounts.AccountError):
            accounts.delete_account("bootstrap.admin", "whatever")


# ---------------------------------------------------------------------------
# Tamper-evident audit trail (analytics.py)
# ---------------------------------------------------------------------------

class TestAuditTrail:
    @pytest.fixture(autouse=True)
    def _isolated_db(self, tmp_path, monkeypatch):
        """Points analytics.py at a fresh, throwaway SQLite file for every
        test in this class - _get_connection() re-reads analytics.DB_PATH
        on every call (see analytics._resolve_backend()), so this fully
        isolates the audit ledger from the app's real maku_site_data.db
        and from every other test module. Necessary specifically here
        because test_hash_chain_integrity_detects_direct_tampering()
        deliberately corrupts a row - that must never leak into the
        durable database the rest of the suite (or a real deployment)
        reads from."""
        st.session_state.clear()
        monkeypatch.setattr("analytics.DB_PATH", str(tmp_path / "test_audit.db"))

    def test_log_audit_event_returns_true_and_is_readable(self):
        ok = log_audit_event(AUDIT_EVENT_LOGIN_SUCCESS, actor="test-user", detail="unit test login")
        assert ok is True
        df = get_audit_log_dataframe()
        assert len(df) >= 1
        newest = df.iloc[0]  # get_audit_log_dataframe() orders newest-first (ORDER BY id DESC)
        assert newest["event_type"] == AUDIT_EVENT_LOGIN_SUCCESS
        assert newest["actor"] == "test-user"

    def test_audit_log_never_raises_even_on_bad_input(self):
        # None/empty values must degrade gracefully, never crash the caller -
        # audit logging must never become a denial-of-service vector.
        ok = log_audit_event(AUDIT_EVENT_LOGIN_SUCCESS, actor="", detail="")
        assert ok in (True, False)

    def test_hash_chain_integrity_holds_for_untampered_log(self):
        log_audit_event(AUDIT_EVENT_LOGIN_SUCCESS, actor="checker-1")
        log_audit_event(AUDIT_EVENT_LOGIN_SUCCESS, actor="checker-2")
        report = verify_audit_log_integrity()
        assert report["ok"] is True
        assert report["first_broken_id"] is None

    def test_hash_chain_integrity_detects_direct_tampering(self):
        import sqlite3
        import analytics as _analytics

        log_audit_event(AUDIT_EVENT_LOGIN_SUCCESS, actor="victim")
        df_before = get_audit_log_dataframe()
        tampered_id = int(df_before.iloc[0]["id"])  # newest-first ordering - this is the row just written

        if _analytics.get_backend_status()["resolved_backend"] != "sqlite":
            pytest.skip("tamper test requires the sqlite backend (no live Postgres in this environment)")

        conn = sqlite3.connect(_analytics.DB_PATH)
        conn.execute("UPDATE audit_log SET detail = 'TAMPERED' WHERE id = ?", (tampered_id,))
        conn.commit()
        conn.close()

        report = verify_audit_log_integrity()
        assert report["ok"] is False
        assert report["first_broken_id"] == tampered_id

    def test_concurrent_writes_keep_the_hash_chain_intact(self):
        """P0 'SECURITY EXPOSURE & AUDIT CONCURRENCY' - MUTEX PROTECTION
        regression test: hammer log_audit_event() from many threads at
        once and confirm the hash chain comes out fully valid. Without
        _AUDIT_CHAIN_LOCK/_lock_audit_chain(), concurrent writers can both
        read the same prev_hash before either commits, forking the chain -
        this test would flake/fail on that race."""
        import concurrent.futures

        def _write(i):
            return log_audit_event(AUDIT_EVENT_LOGIN_SUCCESS, actor=f"racer-{i}", detail=str(i))

        with concurrent.futures.ThreadPoolExecutor(max_workers=16) as ex:
            results = list(ex.map(_write, range(40)))

        assert all(results)
        report = verify_audit_log_integrity()
        assert report["ok"] is True
        assert report["rows_checked"] == 40


class TestDatabaseFailSafe:
    """P0 'DATABASE SAFETY & FAIL-SAFE RUNTIME' - a configured Postgres/
    Supabase backend that can't be reached must freeze writes/reads and
    surface CRITICAL_DB_ERROR_MESSAGE, never silently redirect to SQLite
    or in-memory session_state."""

    @pytest.fixture(autouse=True)
    def _isolated_and_reset(self, tmp_path, monkeypatch):
        import analytics as _analytics
        st.session_state.clear()
        monkeypatch.setattr("analytics.DB_PATH", str(tmp_path / "test_failsafe.db"))
        _analytics.reset_fatal_state_for_testing()
        yield
        # Never let a simulated Postgres outage leak fatal state into
        # every test that runs after this one in the same process.
        monkeypatch.setattr("analytics.DATABASE_URL", "")
        _analytics.reset_fatal_state_for_testing()

    def test_unreachable_configured_postgres_url_is_fatal_not_a_fallback(self, monkeypatch):
        import analytics as _analytics

        monkeypatch.setattr("analytics.DATABASE_URL", "postgresql://baduser:badpass@127.0.0.1:1/nope")

        ok = log_audit_event(AUDIT_EVENT_LOGIN_SUCCESS, actor="tester")
        assert ok is False
        assert _analytics.is_db_fatal() is True

        status = _analytics.get_backend_status()
        assert status["fatal"] is True
        assert status["fatal_message"] == _analytics.CRITICAL_DB_ERROR_MESSAGE

    def test_fatal_state_freezes_writes_no_silent_redirect_to_session_state(self, monkeypatch):
        import analytics as _analytics

        monkeypatch.setattr("analytics.DATABASE_URL", "postgresql://baduser:badpass@127.0.0.1:1/nope")
        log_audit_event(AUDIT_EVENT_LOGIN_SUCCESS, actor="tester")  # trips fatal state
        assert _analytics.is_db_fatal() is True

        result = calculate_solar_albedo_heat_risk(950, 9, 42, "silicon_pv_panels")
        # Audit mandate C3: the failed write raises - it is never reported
        # as saved and never redirected into session_state.
        with pytest.raises(_analytics.PersistenceError):
            log_assessment(st, result)
        assert _analytics.LOG_SESSION_KEY not in st.session_state

        # ...and a failed read is not shown as an empty history either.
        with pytest.raises(_analytics.PersistenceError):
            get_log_dataframe(st)

    def test_default_sqlite_deployment_is_unaffected_by_failsafe_change(self):
        """No DATABASE_URL configured at all -> SQLite remains the
        intended backend, not a 'fallback' the FAIL-FAST directive is
        about - normal session_state degrade-on-failure behavior for a
        genuinely broken local SQLite file must still work exactly as
        before this change."""
        import analytics as _analytics

        assert _analytics.DATABASE_URL == ""
        result = calculate_solar_albedo_heat_risk(950, 9, 42, "silicon_pv_panels")
        log_assessment(st, result)
        assert _analytics.is_db_fatal() is False
        df = get_log_dataframe(st)
        assert not df.empty


# ---------------------------------------------------------------------------
# Enterprise Organization / Project / Site context (analytics.py)
# ---------------------------------------------------------------------------

class TestOrgContext:
    @pytest.fixture(autouse=True)
    def _isolated_db(self, tmp_path, monkeypatch):
        """Fresh, throwaway SQLite file per test - set_org_context() now
        resolves/creates real relational organization/project/site ids
        (P0 'MULTI-TENANT ISOLATION ARCHITECTURE'), so isolating the
        database keeps those ids deterministic and independent of
        whatever other test classes have already written."""
        st.session_state.clear()
        monkeypatch.setattr("analytics.DB_PATH", str(tmp_path / "test_org_context.db"))

    def test_defaults_when_never_set(self):
        # Platform administrator, empty database: the default organization is
        # created and resolved through the server-side access check.
        ctx = get_org_context(st)
        assert ctx["organization"] == DEFAULT_ORGANIZATION
        assert ctx["project"] == DEFAULT_PROJECT
        assert ctx["site"] == ""
        assert isinstance(ctx["organization_id"], int)
        assert isinstance(ctx["project_id"], int)
        assert ctx["site_id"] is None

    def test_set_and_get_round_trip(self):
        set_org_context(st, organization="Acme Corp", project="Tower A", site="North Wing")
        ctx = get_org_context(st)
        assert ctx["organization"] == "Acme Corp"
        assert ctx["project"] == "Tower A"
        assert ctx["site"] == "North Wing"
        # Relational hierarchy: real, positive, distinct ids resolved
        # against the organizations/projects/sites tables.
        assert isinstance(ctx["organization_id"], int) and ctx["organization_id"] > 0
        assert isinstance(ctx["project_id"], int) and ctx["project_id"] > 0
        assert isinstance(ctx["site_id"], int) and ctx["site_id"] > 0

    def test_same_names_resolve_to_the_same_stable_ids(self):
        set_org_context(st, organization="Acme Corp", project="Tower A", site="North Wing")
        first = get_org_context(st)
        set_org_context(st, organization="Acme Corp", project="Tower A", site="North Wing")
        second = get_org_context(st)
        assert first["organization_id"] == second["organization_id"]
        assert first["project_id"] == second["project_id"]
        assert first["site_id"] == second["site_id"]

    def test_different_organizations_resolve_to_different_ids(self):
        set_org_context(st, organization="Acme Corp", project="Tower A", site="North Wing")
        acme_id = get_org_context(st)["organization_id"]
        set_org_context(st, organization="Beta Industries", project="Site 1", site="")
        beta_id = get_org_context(st)["organization_id"]
        assert acme_id != beta_id

    def test_empty_values_fall_back_to_defaults(self):
        set_org_context(st, organization="", project="", site="")
        ctx = get_org_context(st)
        assert ctx["organization"] == DEFAULT_ORGANIZATION
        assert ctx["project"] == DEFAULT_PROJECT

    def test_log_assessment_tags_current_org_context(self):
        set_org_context(st, organization="Acme Corp", project="Tower A", site="North Wing")
        log_assessment(st, calculate_solar_albedo_heat_risk(950, 9, 42, "silicon_pv_panels"))
        df = get_log_dataframe(st)
        assert df.iloc[-1]["organization"] == "Acme Corp"
        assert df.iloc[-1]["project"] == "Tower A"


class TestMultiTenantIsolation:
    """P0 'MULTI-TENANT ISOLATION ARCHITECTURE' - the specific vulnerability
    named in the audit: get_site_alert_log_dataframe() must never leak one
    organization's site alerts into another organization's view."""

    @pytest.fixture(autouse=True)
    def _isolated_db(self, tmp_path, monkeypatch):
        st.session_state.clear()
        monkeypatch.setattr("analytics.DB_PATH", str(tmp_path / "test_tenant_isolation.db"))

    def _alert(self, tenant, worker, **extra):
        import analytics as _analytics
        set_org_context(st, organization=tenant, **extra)
        _analytics.log_site_alert(worker, "physiological_strain", "CRITICAL", "Heat strain",
                                  module="Worker Physiology", **get_org_context(st))

    def test_site_alert_log_filters_by_organization(self):
        import analytics as _analytics

        self._alert("Tenant Alpha", "Worker_A1")
        self._alert("Tenant Beta", "Worker_B1")

        set_org_context(st, organization="Tenant Alpha")
        alpha_view = _analytics.get_site_alert_log_dataframe(st)
        set_org_context(st, organization="Tenant Beta")
        beta_view = _analytics.get_site_alert_log_dataframe(st)

        assert list(alpha_view["worker_or_site_id"]) == ["Worker_A1"]
        assert list(beta_view["worker_or_site_id"]) == ["Worker_B1"]

    def test_site_alert_log_resolves_organization_id(self):
        import analytics as _analytics

        self._alert("Tenant Gamma", "Worker_C1", project="Project X", site="Site 9")
        df = _analytics.get_site_alert_log_dataframe(st)
        assert len(df) == 1
        assert int(df.iloc[0]["organization_id"]) == get_org_context(st)["organization_id"]
        assert int(df.iloc[0]["site_id"]) == get_org_context(st)["site_id"]

    def test_all_organizations_view_is_platform_admin_only(self):
        import analytics as _analytics

        self._alert("Tenant Alpha", "Worker_A1")
        self._alert("Tenant Beta", "Worker_B1")
        assert len(_analytics.get_site_alert_log_dataframe(st, all_organizations=True)) == 2


# ---------------------------------------------------------------------------
# Regulatory threshold classification badges (regulatory_country_thresholds.py)
# ---------------------------------------------------------------------------

class TestRegulatoryThresholdBadges:
    _TOPICS = [
        "heat_stress", "wind_shear", "air_quality_ambient", "air_quality_occupational",
        "noise", "silica", "uv_heat", "cold_stress", "remote_comms", "midday_ban",
    ]

    def test_every_registered_country_and_topic_resolves_without_error(self):
        for country_code in list(REGULATORY_PROFILES.keys()) + ["NOT_A_REAL_COUNTRY"]:
            for topic in self._TOPICS:
                badge = get_threshold_category_badge(country_code, topic)
                assert badge["category"] in THRESHOLD_CATEGORY_META
                assert badge["label"].startswith("[") and badge["label"].endswith("]")

    def test_exact_required_category_labels_are_present(self):
        labels = {meta["label"] for meta in THRESHOLD_CATEGORY_META.values()}
        assert labels == {
            "[LEGAL REQUIREMENT]", "[STANDARD]", "[GUIDANCE]",
            "[SITE/OEM REQUIREMENT]", "[MAKU SCREENING VALUE]",
        }

    def test_crane_wind_shear_is_never_shown_as_a_legal_requirement(self):
        """Every country profile explicitly documents crane wind-shear as
        deferring to manufacturer/OEM load charts, never a cited statutory
        number - the badge must never claim otherwise."""
        for country_code in REGULATORY_PROFILES:
            badge = get_threshold_category_badge(country_code, "wind_shear")
            assert badge["category"] != "LEGAL_REQUIREMENT"

    def test_unregistered_country_defaults_to_least_authoritative_category(self):
        badge = get_threshold_category_badge("ATLANTIS", "heat_stress")
        assert badge["category"] == "MAKU_SCREENING_VALUE"

    def test_render_regulatory_badge_does_not_raise(self):
        mock_st = MagicMock()
        render_regulatory_badge(mock_st, "USA", "heat_stress")
        assert mock_st.markdown.called


# ---------------------------------------------------------------------------
# HSE decision-support disclaimer (ui_helpers.py)
# ---------------------------------------------------------------------------

class TestHseDisclaimer:
    _REQUIRED_TEXT = (
        "MAKU HSE Decision-Support System — Results are intended for risk "
        "screening and decision support and do not replace a competent "
        "person's assessment, engineering analysis, statutory requirement, "
        "manufacturer instruction or formal specialist study."
    )

    def test_exact_required_wording(self):
        assert HSE_DISCLAIMER_TEXT == self._REQUIRED_TEXT

    def test_render_compact_calls_warning_with_exact_text(self):
        mock_st = MagicMock()
        render_hse_disclaimer(mock_st, lang="en", compact=True)
        mock_st.warning.assert_called_once()
        assert mock_st.warning.call_args.args[0] == HSE_DISCLAIMER_TEXT

    def test_render_full_container_includes_exact_text(self):
        mock_st = MagicMock()
        mock_st.container.return_value.__enter__.return_value = mock_st
        mock_st.container.return_value.__exit__.return_value = False
        render_hse_disclaimer(mock_st, lang="en", compact=False)
        markdown_calls = "".join(str(c) for c in mock_st.markdown.call_args_list)
        assert HSE_DISCLAIMER_TEXT in markdown_calls

    def test_disclaimer_survives_pdf_safe_encoding_including_em_dash(self):
        """Regression test for the cp1252-vs-latin1 fpdf2 bug this audit
        found and fixed: the em dash in the required wording must survive
        the PDF text sanitizer, not be silently dropped. fpdf2's core-font
        rendering path re-encodes the returned string as raw latin-1 bytes
        and interprets each byte per WinAnsiEncoding (cp1252) - so the byte
        _pdf_safe() produces for the em dash must equal cp1252's own
        encoding of an em dash, not the (different, wrong) plain-latin-1
        encoding the original buggy version produced."""
        from ui_helpers import _pdf_safe
        assert "—" in HSE_DISCLAIMER_TEXT  # sanity: the source text really has an em dash
        safe_text = _pdf_safe(HSE_DISCLAIMER_TEXT)
        em_dash_index = HSE_DISCLAIMER_TEXT.index("—")
        produced_byte = safe_text.encode("latin-1")[em_dash_index]
        expected_byte = "—".encode("cp1252")[0]
        assert produced_byte == expected_byte


# ---------------------------------------------------------------------------
# AI advisory layer configuration externalization (ai_advisor.py)
# ---------------------------------------------------------------------------

class TestAiConfigExternalization:
    def test_defaults_match_original_hardcoded_values_when_unconfigured(self, monkeypatch):
        monkeypatch.setattr(ai_advisor.st, "secrets", {})
        monkeypatch.delenv("MAKU_AI_MODEL", raising=False)
        monkeypatch.delenv("MAKU_AI_API_BASE_URL", raising=False)
        monkeypatch.delenv("MAKU_AI_WEB_SEARCH_MAX_USES", raising=False)
        cfg = ai_advisor._resolve_ai_config()
        assert cfg["model"] == "claude-sonnet-4-5"
        assert cfg["api_base_url"] == "https://api.anthropic.com/v1/messages"
        assert cfg["web_search_max_uses"] == 3

    def test_env_vars_override_defaults(self, monkeypatch):
        monkeypatch.setattr(ai_advisor.st, "secrets", {})
        monkeypatch.setenv("MAKU_AI_MODEL", "claude-test-model")
        monkeypatch.setenv("MAKU_AI_API_BASE_URL", "https://gateway.example.com/v1/messages")
        monkeypatch.setenv("MAKU_AI_WEB_SEARCH_MAX_USES", "7")
        cfg = ai_advisor._resolve_ai_config()
        assert cfg["model"] == "claude-test-model"
        assert cfg["api_base_url"] == "https://gateway.example.com/v1/messages"
        assert cfg["web_search_max_uses"] == 7

    def test_secrets_take_priority_over_env_vars(self, monkeypatch):
        monkeypatch.setattr(ai_advisor.st, "secrets", {
            "ai": {"model": "claude-from-secrets", "api_base_url": "https://secrets.example.com",
                   "web_search_max_uses": 9},
        })
        monkeypatch.setenv("MAKU_AI_MODEL", "claude-from-env")
        cfg = ai_advisor._resolve_ai_config()
        assert cfg["model"] == "claude-from-secrets"
        assert cfg["web_search_max_uses"] == 9

    def test_no_server_side_api_key_configured_by_default(self, monkeypatch):
        monkeypatch.setattr(ai_advisor.st, "secrets", {})
        monkeypatch.delenv("MAKU_AI_API_KEY", raising=False)
        cfg = ai_advisor._resolve_ai_config()
        assert cfg["api_key"] is None

    def test_server_side_api_key_from_secrets(self, monkeypatch):
        monkeypatch.setattr(ai_advisor.st, "secrets", {"ai": {"api_key": "sk-from-secrets"}})
        cfg = ai_advisor._resolve_ai_config()
        assert cfg["api_key"] == "sk-from-secrets"

    def test_server_side_api_key_from_env(self, monkeypatch):
        monkeypatch.setattr(ai_advisor.st, "secrets", {})
        monkeypatch.setenv("MAKU_AI_API_KEY", "sk-from-env")
        cfg = ai_advisor._resolve_ai_config()
        assert cfg["api_key"] == "sk-from-env"

    def test_get_configured_ai_api_key_reflects_ai_config(self, monkeypatch):
        monkeypatch.setattr(ai_advisor, "_AI_CONFIG", {"api_key": "sk-live-value"})
        assert ai_advisor.get_configured_ai_api_key() == "sk-live-value"
        monkeypatch.setattr(ai_advisor, "_AI_CONFIG", {"api_key": None})
        assert ai_advisor.get_configured_ai_api_key() is None

    def test_ai_layer_failure_never_propagates_past_generate_narrative(self):
        """generate_narrative() must always return a usable string, even if
        the network call raises unexpectedly - the deterministic risk
        engine's own output must never depend on the AI layer succeeding."""
        result = calculate_solar_albedo_heat_risk(950, 9, 42, "silicon_pv_panels")
        controls = get_controls(result)
        with patch("ai_advisor.requests.post", side_effect=RuntimeError("simulated failure")):
            narrative = generate_narrative(result, controls, api_key="fake-key", lang="en")
        assert isinstance(narrative, str) and narrative


# ===========================================================================
# HSE Auditor corrective-action overhaul: Risk Matrix, Heat-Stress Upgrade,
# Stop-Work Trigger Registry, 2-stage Residual Risk workflow, Evidence &
# Traceability, Regulatory Algorithm Validation.
# ===========================================================================

class TestRiskMatrixEngine:
    """risk_matrix.py: the shared Likelihood x Severity scoring engine
    every module's risk_matrix key is built from."""

    def test_matrix_score_rejects_out_of_range_inputs(self):
        """Audit A4 regression: invalid axis values were silently clamped."""
        assert matrix_score(5, 5) == 25
        assert matrix_score(1, 1) == 1
        for bad in ((0, 10), (-3, 99), (2.9, 3), (3, None), (True, 3)):
            with pytest.raises(ValueError):
                matrix_score(*bad)

    @pytest.mark.parametrize("score,expected_band", [
        (1, "Low"), (4, "Low"),
        (5, "Moderate"), (9, "Moderate"),
        (10, "High"), (15, "High"),
        (16, "Extreme"), (25, "Extreme"),
    ])
    def test_matrix_band_boundaries(self, score, expected_band):
        """Exact hardcoded band thresholds the audit requires: Low 1-4,
        Moderate 5-9, High 10-15, Extreme/Critical 16-25."""
        assert matrix_band(score) == expected_band

    def test_severity_from_band_maps_both_vocabularies(self):
        assert severity_from_band("LOW") == severity_from_band("Low") == 1
        assert severity_from_band("MODERATE") == severity_from_band("Moderate") == 3
        assert severity_from_band("HIGH") == severity_from_band("High") == 4
        assert severity_from_band("CRITICAL") == severity_from_band("Extreme") == severity_from_band("EXTREME") == 5

    def test_severity_from_band_unrecognized_label_is_an_error(self):
        """Audit A5 regression: an unknown band no longer becomes severity 3."""
        with pytest.raises(ValueError):
            severity_from_band("not_a_real_band")

    def test_likelihood_from_margin_boundary_behavior(self):
        # Already at/past the threshold -> almost certain (5)
        assert likelihood_from_margin(current_value=40, threshold=35, comfortable_margin=10) == 5
        assert likelihood_from_margin(current_value=35, threshold=35, comfortable_margin=10) == 5
        # Comfortably clear of the threshold -> rare (1)
        assert likelihood_from_margin(current_value=0, threshold=35, comfortable_margin=10) == 1
        # Monotonic: likelihood never decreases as current_value rises toward the threshold
        values = [likelihood_from_margin(v, threshold=35, comfortable_margin=10) for v in range(0, 40, 5)]
        assert values == sorted(values)

    def test_score_hazard_structure(self):
        h = score_hazard("Test hazard", likelihood=4, severity=5, note="unit test note")
        assert h == {
            "name": "Test hazard", "likelihood": 4, "severity": 5,
            "score": 20, "band": "Extreme", "note": "unit test note",
        }

    def test_aggregate_risk_matrix_worst_hazard_governs(self):
        hazards = [
            score_hazard("Low hazard", 1, 1),
            score_hazard("Worst hazard", 5, 5),
            score_hazard("Mid hazard", 3, 3),
        ]
        result = aggregate_risk_matrix(hazards)
        assert result["overall_score"] == 25
        assert result["overall_band"] == "Extreme"
        assert result["governing_hazard"] == "Worst hazard"
        assert result["hazards"] == hazards

    def test_aggregate_risk_matrix_empty_list_is_an_error(self):
        """Audit A5 regression: no scored hazard used to report 'Low'."""
        with pytest.raises(ValueError):
            aggregate_risk_matrix([])


class TestApplyControlsResidualRisk:
    """2-stage workflow: Initial Risk -> Applied Controls -> Residual Risk.
    Methodology: each applied control reduces the GOVERNING hazard's
    likelihood by 1, floored at 1; severity is never reduced."""

    def _initial_matrix(self):
        # Secondary hazard's score (2*2=4) is deliberately kept below the
        # governing hazard's fully-reduced floor score (1*5=5), so tests
        # below can assert the floor is reached without the secondary
        # hazard taking over as governing.
        return aggregate_risk_matrix([
            score_hazard("Governing hazard", 5, 5, note="worst"),
            score_hazard("Secondary hazard", 2, 2, note="secondary"),
        ])

    def test_zero_controls_applied_leaves_score_unchanged(self):
        initial = self._initial_matrix()
        residual = apply_controls_residual_risk(initial, 0)
        assert residual["overall_score"] == initial["overall_score"]
        assert residual["likelihood_reduction_applied"] == 0
        assert residual["controls_applied_count"] == 0

    def test_reduction_is_monotonic_and_floored_at_likelihood_1(self):
        initial = self._initial_matrix()
        scores = [apply_controls_residual_risk(initial, n)["overall_score"] for n in range(0, 8)]
        assert scores == sorted(scores, reverse=True), "score must never increase as more controls are applied"
        # Governing hazard likelihood=5, severity=5: floor is likelihood=1 -> score=5 (Moderate),
        # never lower - severity is never reduced by this function.
        assert scores[-1] == 5
        assert apply_controls_residual_risk(initial, 4)["overall_score"] == \
               apply_controls_residual_risk(initial, 100)["overall_score"] == 5

    def test_severity_is_never_reduced(self):
        initial = self._initial_matrix()
        for n in (1, 2, 3, 4, 10):
            residual = apply_controls_residual_risk(initial, n)
            governing = next(h for h in residual["hazards"] if h["name"] == "Governing hazard")
            assert governing["severity"] == 5

    def test_a_different_hazard_can_become_governing_after_reduction(self):
        """If reducing the initial governing hazard's likelihood enough
        brings it below a different hazard's score, that other hazard must
        correctly become the new governing hazard (full re-aggregation,
        not an isolated single-hazard recompute)."""
        initial = aggregate_risk_matrix([
            score_hazard("Reducible hazard", 5, 4, note="starts worst: score 20"),
            score_hazard("Stubborn hazard", 4, 4, note="score 16, doesn't change"),
        ])
        assert initial["governing_hazard"] == "Reducible hazard"
        residual = apply_controls_residual_risk(initial, 2)  # 5 -> 3, score 12 < 16
        assert residual["overall_score"] == 16
        assert residual["governing_hazard"] == "Stubborn hazard"

    def test_negative_controls_applied_treated_as_zero(self):
        initial = self._initial_matrix()
        residual = apply_controls_residual_risk(initial, -5)
        assert residual["controls_applied_count"] == 0
        assert residual["overall_score"] == initial["overall_score"]

    def test_empty_risk_matrix_does_not_crash(self):
        empty = {"hazards": [], "overall_score": 0, "overall_band": "Low", "governing_hazard": None}
        residual = apply_controls_residual_risk(empty, 3)
        assert residual["hazards"] == []
        assert residual["controls_applied_count"] == 3
        assert residual["likelihood_reduction_applied"] == 0


class TestRiskMatrixWiringAcrossAllModules:
    """Every calculate_*_kinetic_risk() must carry a well-formed
    risk_matrix key (Task: risk algorithm transparency & matrix scoring)."""

    LOW_RISK_CALLS = [
        lambda: calculate_solar_albedo_heat_risk(ghi=300, uv_index=3, ambient_temp=24, surface_type="pure_desert_sand"),
        lambda: calculate_marine_humidex_risk(ambient_temp=24, relative_humidity=55, wind_speed=8),
        lambda: calculate_underground_kinetic_risk(ambient_temp=22, geothermal_humidity=55,
                                                     particulate_matter_pm25=20, gas_co_ppm=5),
        lambda: calculate_high_rise_kinetic_risk(ground_wind_speed_knots=8, floor_level=5, crane_load_mass_tons=10),
        lambda: calculate_datacenter_kinetic_risk(electrical_load_kw=100, hot_aisle_temp=26,
                                                    ceiling_void_confined=False, gas_system_armed=False,
                                                    label_incident_energy_cal=2.0),
        lambda: calculate_wind_energy_kinetic_risk(6.0),
        lambda: calculate_mining_quarrying_kinetic_risk(respirable_silica_ugm3=10, measured_noise_dba=75,
                                                          noise_exposure_hours=8, measured_vibration_aw_ms2=0.2,
                                                          vibration_exposure_hours=8),
        lambda: calculate_marine_port_kinetic_risk(current_tide_level_m=2.0, required_min_clearance_m=1.0,
                                                     is_night_operation=False, measured_illuminance_lux=200,
                                                     hardware_years_in_service=1),
    ]

    HIGH_RISK_CALLS = [
        lambda: calculate_solar_albedo_heat_risk(ghi=1100, uv_index=6, ambient_temp=48, surface_type="silicon_pv_panels"),
        lambda: calculate_marine_humidex_risk(ambient_temp=34, relative_humidity=98, wind_speed=27),
        lambda: calculate_underground_kinetic_risk(ambient_temp=35, geothermal_humidity=95,
                                                     particulate_matter_pm25=40, gas_co_ppm=8),
        lambda: calculate_high_rise_kinetic_risk(ground_wind_speed_knots=25, floor_level=90, crane_load_mass_tons=15),
        lambda: calculate_datacenter_kinetic_risk(electrical_load_kw=1300, hot_aisle_temp=48,
                                                    ceiling_void_confined=True, gas_system_armed=True),
        lambda: calculate_wind_energy_kinetic_risk(22.0, is_offshore=True, significant_wave_height_m=2.5,
                                                     flash_to_bang_sec=10),
        lambda: calculate_mining_quarrying_kinetic_risk(respirable_silica_ugm3=60, measured_noise_dba=105,
                                                          noise_exposure_hours=8, measured_vibration_aw_ms2=1.5,
                                                          vibration_exposure_hours=8),
        lambda: calculate_marine_port_kinetic_risk(current_tide_level_m=1.1, required_min_clearance_m=1.0,
                                                     is_night_operation=True, measured_illuminance_lux=20,
                                                     hardware_years_in_service=20),
    ]

    @pytest.mark.parametrize("make_result", LOW_RISK_CALLS + HIGH_RISK_CALLS)
    def test_every_module_returns_well_formed_risk_matrix(self, make_result):
        result = make_result()
        rm = result.get("risk_matrix")
        assert rm is not None, f"{result['module']} is missing risk_matrix"
        assert rm["hazards"], f"{result['module']} risk_matrix has no hazards"
        assert 1 <= rm["overall_score"] <= 25
        assert rm["overall_band"] in ("Low", "Moderate", "High", "Extreme")
        assert rm["governing_hazard"] in {h["name"] for h in rm["hazards"]}
        for h in rm["hazards"]:
            assert 1 <= h["likelihood"] <= 5
            assert 1 <= h["severity"] <= 5
            assert h["score"] == h["likelihood"] * h["severity"]

    def test_low_risk_inputs_do_not_saturate_to_extreme(self):
        """Regression guard: every low-risk scenario above must land in a
        low band, not silently saturate at Extreme regardless of input."""
        for make_result in self.LOW_RISK_CALLS:
            result = make_result()
            assert result["risk_matrix"]["overall_band"] in ("Low", "Moderate"), \
                f"{result['module']} low-risk input unexpectedly scored {result['risk_matrix']['overall_band']}"

    def test_high_risk_inputs_reach_high_or_extreme(self):
        for make_result in self.HIGH_RISK_CALLS:
            result = make_result()
            assert result["risk_matrix"]["overall_band"] in ("High", "Extreme"), \
                f"{result['module']} high-risk input unexpectedly scored {result['risk_matrix']['overall_band']}"

    def test_marine_port_tide_clearance_direction_is_not_inverted(self):
        """Regression test for a real bug caught during development: tide
        clearance margin and corrosion remaining-capacity are both
        "higher is safer" readings, unlike every other hazard driver in
        this codebase. A comfortably safe clearance/capacity must score a
        LOW likelihood on its own hazard entry, not a spuriously high one."""
        r = calculate_marine_port_kinetic_risk(
            current_tide_level_m=2.0, required_min_clearance_m=1.0,  # 1.0 m margin, well above thresholds
            is_night_operation=False, measured_illuminance_lux=200,
            hardware_years_in_service=1,  # ~97.5% capacity remaining
        )
        tide_hazard = next(h for h in r["risk_matrix"]["hazards"] if h["name"] == "Tide clearance margin")
        corrosion_hazard = next(h for h in r["risk_matrix"]["hazards"]
                                 if h["name"] == "Splash-zone hardware corrosion capacity loss")
        assert tide_hazard["likelihood"] == 1, "safe tide clearance must not score a high likelihood"
        assert corrosion_hazard["likelihood"] == 1, "near-100% remaining capacity must not score a high likelihood"
        assert r["risk_matrix"]["overall_band"] == "Low"

    def test_marine_port_critical_tide_and_corrosion_score_high_likelihood(self):
        """Inverse of the above: a genuinely unsafe (small) clearance
        margin and badly corroded hardware must still score correctly in
        the unsafe direction."""
        r = calculate_marine_port_kinetic_risk(
            current_tide_level_m=1.0, required_min_clearance_m=1.0,  # 0 m margin: critical
            is_night_operation=False, measured_illuminance_lux=200,
            hardware_years_in_service=20,  # 50% remaining capacity: critical
        )
        tide_hazard = next(h for h in r["risk_matrix"]["hazards"] if h["name"] == "Tide clearance margin")
        corrosion_hazard = next(h for h in r["risk_matrix"]["hazards"]
                                 if h["name"] == "Splash-zone hardware corrosion capacity loss")
        assert tide_hazard["likelihood"] == 5
        assert corrosion_hazard["likelihood"] == 5
        assert r["risk_matrix"]["overall_band"] == "Extreme"


class TestISO7243HeatStress:
    """calculate_iso7243_heat_stress(): ACGIH TLV + ISO 7243 occupational
    heat-stress screen with workload/metabolic category, Clothing
    Adjustment Factor, acclimatization, and a work/rest-ratio solver."""

    def test_comfortable_case_is_low_and_no_override(self):
        r = calculate_iso7243_heat_stress(workload_category="light", clothing_type="work_clothes",
                                           acclimatized=False, requested_work_rest_ratio="100/0",
                                           air_temp_c=24, relative_humidity_pct=40)
        _assert_standard_shape(r)
        assert r["risk_band"] == "LOW"
        assert r["safety_override"] is False
        assert r["recommended_work_rest_ratio"] == "100/0"

    def test_hot_moderate_work_recommends_a_stricter_ratio_without_stopping_work(self):
        r = calculate_iso7243_heat_stress(workload_category="moderate", clothing_type="work_clothes",
                                           acclimatized=False, requested_work_rest_ratio="100/0",
                                           wbgt_measured_c=29.0)
        assert r["requested_ratio_exceeds"] is True
        assert r["recommended_work_rest_ratio"] in ("75/25", "50/50", "25/75")
        assert r["safety_override"] is False

    def test_extreme_wbgt_with_heavy_clothing_forces_stop_work(self):
        r = calculate_iso7243_heat_stress(workload_category="heavy", clothing_type="double_layer_woven_coveralls",
                                           acclimatized=False, requested_work_rest_ratio="25/75",
                                           wbgt_measured_c=32.0)
        assert r["safety_override"] is True
        assert r["recommended_work_rest_ratio"] is None
        assert r["risk_band"] == "CRITICAL"

    def test_acclimatized_worker_gets_more_headroom_than_unacclimatized(self):
        unacclimatized = calculate_iso7243_heat_stress(workload_category="moderate", clothing_type="work_clothes",
                                                         acclimatized=False, wbgt_measured_c=28.2)
        acclimatized = calculate_iso7243_heat_stress(workload_category="moderate", clothing_type="work_clothes",
                                                       acclimatized=True, wbgt_measured_c=28.2)
        assert unacclimatized["requested_ratio_exceeds"] is True
        assert acclimatized["requested_ratio_exceeds"] is False

    def test_vapor_barrier_ppe_always_forces_stop_work_and_monitoring_flag(self):
        r = calculate_iso7243_heat_stress(workload_category="light", clothing_type="vapor_barrier_coveralls",
                                           acclimatized=True, wbgt_measured_c=18.0)
        assert r["safety_override"] is True
        assert r["requires_physiological_monitoring"] is True

    def test_very_heavy_continuous_100_0_is_not_applicable(self):
        """ACGIH's table has no continuous (100/0) very_heavy cell - must
        report None rather than a fabricated number."""
        r = calculate_iso7243_heat_stress(workload_category="very_heavy", clothing_type="work_clothes",
                                           acclimatized=False, requested_work_rest_ratio="100/0",
                                           wbgt_measured_c=20.0)
        assert r["requested_ratio_limit_c"] is None

    def test_missing_wbgt_and_temp_rh_raises_value_error(self):
        with pytest.raises(ValueError):
            calculate_iso7243_heat_stress(workload_category="light")

    def test_clothing_adjustment_factor_increases_effective_wbgt(self):
        bare = calculate_iso7243_heat_stress(clothing_type="work_clothes", wbgt_measured_c=25.0)
        insulated = calculate_iso7243_heat_stress(clothing_type="double_layer_woven_coveralls", wbgt_measured_c=25.0)
        assert insulated["effective_wbgt_c"] > bare["effective_wbgt_c"]
        assert insulated["effective_wbgt_c"] - bare["effective_wbgt_c"] == pytest.approx(
            CLOTHING_ADJUSTMENT_FACTOR_C["double_layer_woven_coveralls"]
        )

    def test_risk_matrix_present_and_well_formed(self):
        r = calculate_iso7243_heat_stress(workload_category="heavy", clothing_type="vapor_barrier_coveralls",
                                           acclimatized=False, wbgt_measured_c=30.0)
        rm = r["risk_matrix"]
        assert rm["hazards"]
        assert 1 <= rm["overall_score"] <= 25


class TestStopWorkTriggerRegistry:
    def test_registry_covers_all_nine_modules_with_required_fields(self):
        assert len(STOP_WORK_TRIGGERS) == 9
        required = {"module", "trigger", "threshold", "source_constant", "result_key", "profile_dependent"}
        for entry in STOP_WORK_TRIGGERS:
            assert set(entry.keys()) == required
            assert entry["module"] and entry["trigger"] and entry["threshold"]
            assert isinstance(entry["profile_dependent"], bool)

    def test_get_stop_work_triggers_no_filter_returns_everything(self):
        assert get_stop_work_triggers() == STOP_WORK_TRIGGERS
        assert get_stop_work_triggers(None) == STOP_WORK_TRIGGERS

    def test_get_stop_work_triggers_filters_by_module_substring(self):
        result = get_stop_work_triggers("Solar")
        assert len(result) == 1
        assert result[0]["module"] == "Solar (Desert)"

    def test_get_stop_work_triggers_unknown_module_returns_full_registry(self):
        assert get_stop_work_triggers("not_a_real_module_xyz") == STOP_WORK_TRIGGERS


class TestFormulaStandardsMap:
    """Regulatory Algorithm Validation: every scoring formula mapped
    against its claimed standard, with an honest Direct/Adapted/
    Illustrative status."""

    VALID_STATUSES = {"Direct implementation", "Adapted / approximated", "Illustrative (not standards-derived)"}

    def test_every_entry_has_required_fields_and_a_valid_status(self):
        assert len(FORMULA_STANDARDS_MAP) > 0
        required = {"function", "module", "formula_summary", "cited_standards", "validation_status", "caveat"}
        for entry in FORMULA_STANDARDS_MAP:
            assert set(entry.keys()) == required
            assert entry["validation_status"] in self.VALID_STATUSES
            assert isinstance(entry["cited_standards"], list) and entry["cited_standards"]
            assert entry["caveat"], f"{entry['function']} must document a caveat, even if empty-ish"

    def test_datacenter_arc_flash_is_never_presented_as_certified(self):
        """The datacenter arc-flash figure comes from an equipment label or
        a Lee screening calculation - never claimed as an IEEE 1584 result."""
        entry = get_formula_standard("calculate_datacenter_kinetic_risk() arc_flash_energy_cal")
        assert entry is not None
        assert entry["validation_status"] != "Direct implementation"
        assert "IEEE 1584" in entry["caveat"]
        assert "load" in entry["formula_summary"].lower()  # states load is NOT used

    def test_get_formula_standard_unknown_returns_none(self):
        assert get_formula_standard("nonexistent_formula_xyz") is None

    def test_get_all_formula_standards_returns_full_list(self):
        assert get_all_formula_standards() == FORMULA_STANDARDS_MAP


class TestEvidenceTraceability:
    """analytics.build_evidence_traceability(): Data Source, Geographic
    Location/Site, Timestamp, Measuring Equipment/Sensor Model."""

    def test_auto_mode_labeled_as_live_feed(self):
        st.session_state.clear()
        result = calculate_solar_albedo_heat_risk(ghi=300, uv_index=3, ambient_temp=24, surface_type="pure_desert_sand")
        evidence = build_evidence_traceability(st, result, data_mode="auto", sensor_model="")
        assert "Live" in evidence["Data Source"]

    def test_manual_mode_labeled_as_manual_entry(self):
        st.session_state.clear()
        result = calculate_solar_albedo_heat_risk(ghi=300, uv_index=3, ambient_temp=24, surface_type="pure_desert_sand")
        evidence = build_evidence_traceability(st, result, data_mode="manual", sensor_model="")
        assert "Manual" in evidence["Data Source"]

    def test_blank_sensor_model_is_honestly_labeled_not_fabricated(self):
        st.session_state.clear()
        result = calculate_solar_albedo_heat_risk(ghi=300, uv_index=3, ambient_temp=24, surface_type="pure_desert_sand")
        evidence = build_evidence_traceability(st, result, data_mode="manual", sensor_model="")
        assert evidence["Measuring Equipment / Sensor Model"] == "Not specified / simulated input"

    def test_provided_sensor_model_is_captured_verbatim(self):
        st.session_state.clear()
        result = calculate_solar_albedo_heat_risk(ghi=300, uv_index=3, ambient_temp=24, surface_type="pure_desert_sand")
        evidence = build_evidence_traceability(st, result, data_mode="manual", sensor_model="Kestrel 5400")
        assert evidence["Measuring Equipment / Sensor Model"] == "Kestrel 5400"

    def test_geographic_location_reuses_org_context(self):
        st.session_state.clear()
        set_org_context(st, organization="Acme Corp", project="Tower A", site="Zone 3")
        result = calculate_solar_albedo_heat_risk(ghi=300, uv_index=3, ambient_temp=24, surface_type="pure_desert_sand")
        evidence = build_evidence_traceability(st, result, data_mode="manual")
        assert evidence["Geographic Location - Organization"] == "Acme Corp"
        assert evidence["Geographic Location - Project"] == "Tower A"
        assert evidence["Geographic Location - Site"] == "Zone 3"

    def test_timestamp_is_present_and_utc_labeled(self):
        st.session_state.clear()
        result = calculate_solar_albedo_heat_risk(ghi=300, uv_index=3, ambient_temp=24, surface_type="pure_desert_sand")
        evidence = build_evidence_traceability(st, result, data_mode="manual")
        assert "UTC" in evidence["Assessment Timestamp (UTC)"]


class TestOfficialReportWithEvidence:
    """render_official_report()/_build_report_pdf() must accept an
    optional evidence block (backward compatible with evidence=None) and
    produce a valid PDF either way."""

    def test_pdf_builds_with_evidence_block(self):
        st.session_state.clear()
        result = calculate_solar_albedo_heat_risk(ghi=300, uv_index=3, ambient_temp=24, surface_type="pure_desert_sand")
        evidence = build_evidence_traceability(st, result, data_mode="auto", sensor_model="Test Sensor")
        pdf_bytes = _build_report_pdf(result, "narrative", ["control"], [], [], "2026-01-01 00:00 UTC", "en",
                                       evidence=evidence)
        assert pdf_bytes[:4] == b"%PDF"

    def test_pdf_builds_without_evidence_backward_compatible(self):
        result = calculate_solar_albedo_heat_risk(ghi=300, uv_index=3, ambient_temp=24, surface_type="pure_desert_sand")
        pdf_bytes = _build_report_pdf(result, "narrative", ["control"], [], [], "2026-01-01 00:00 UTC", "en")
        assert pdf_bytes[:4] == b"%PDF"


# ---------------------------------------------------------------------------
# AI error hygiene: failures never cached, no raw exception text, per-key cache
# ---------------------------------------------------------------------------

class TestAIErrorHygiene:
    def _ok(self, text):
        resp = MagicMock()
        resp.raise_for_status.return_value = None
        resp.json.return_value = {"content": [{"type": "text", "text": text}]}
        return resp

    def _result(self, wind):
        # A unique input per test so the shared st.cache_data store can't
        # make one test depend on another.
        return calculate_high_rise_kinetic_risk(wind, 10, 10)

    def test_rate_limit_is_not_cached_and_next_call_recovers(self):
        import requests as _requests
        from ai_advisor import generate_narrative_cached
        result = self._result(11.11)
        controls = get_controls(result)
        err = _requests.exceptions.HTTPError("429 Client Error: Too Many Requests for url: https://api.anthropic.com/v1/messages")
        with patch("ai_advisor.requests.post", side_effect=err):
            first = generate_narrative_cached(result, controls, "key-A", "en")
        assert "rate limit" in first.lower()
        with patch("ai_advisor.requests.post", return_value=self._ok("LIVE AI TEXT")) as mock_post:
            second = generate_narrative_cached(result, controls, "key-A", "en")
        assert second == "LIVE AI TEXT"
        assert mock_post.call_count == 1

    def test_success_is_cached(self):
        from ai_advisor import generate_narrative_cached
        result = self._result(12.22)
        controls = get_controls(result)
        with patch("ai_advisor.requests.post", return_value=self._ok("CACHED TEXT")) as mock_post:
            a = generate_narrative_cached(result, controls, "key-A", "en")
            b = generate_narrative_cached(result, controls, "key-A", "en")
        assert a == b == "CACHED TEXT"
        assert mock_post.call_count == 1

    def test_cache_is_separate_per_api_key(self):
        from ai_advisor import generate_narrative_cached
        result = self._result(13.33)
        controls = get_controls(result)
        with patch("ai_advisor.requests.post", return_value=self._ok("PAID BY KEY A")):
            generate_narrative_cached(result, controls, "key-A", "en")
        with patch("ai_advisor.requests.post", side_effect=Exception("401 invalid x-api-key")):
            other = generate_narrative_cached(result, controls, "key-B-invalid", "en")
        assert "PAID BY KEY A" not in other

    def test_raw_exception_text_never_shown(self):
        result = self._result(14.44)
        controls = get_controls(result)
        with patch("ai_advisor.requests.post", side_effect=Exception("https://internal.example/secret?token=xyz")):
            text = generate_narrative(result, controls, api_key="k", lang="en")
        assert "secret" not in text and "token" not in text and "http" not in text

    def test_background_job_cap_returns_none_when_full(self, monkeypatch):
        import threading
        import ai_advisor
        monkeypatch.setattr(ai_advisor, "_AI_JOB_SLOTS", threading.BoundedSemaphore(1))
        monkeypatch.setattr(ai_advisor, "ANTHROPIC_SDK_AVAILABLE", True)
        assert ai_advisor._AI_JOB_SLOTS.acquire(blocking=False)  # occupy the only slot
        try:
            r = self._result(15.55)
            assert ai_advisor.start_narrative_background_job(r, get_controls(r), "k") is None
        finally:
            ai_advisor._AI_JOB_SLOTS.release()


# ---------------------------------------------------------------------------
# Mobile shell bridge, push registry, site photos in the PDF, Streamlit config
# ---------------------------------------------------------------------------

class TestMobileIntegration:
    @pytest.fixture(autouse=True)
    def _db(self, tmp_path, monkeypatch):
        monkeypatch.setattr("analytics.DB_PATH", str(tmp_path / "mobile.db"))
        st.session_state.clear()

    def test_bridge_is_inert_outside_the_shell(self):
        import mobile_bridge
        assert mobile_bridge.in_mobile_shell() is False
        assert mobile_bridge.request_native_location() == {"error": {"code": 2, "message": "not-in-shell"}}
        assert mobile_bridge.bridge_request("hello", key="x") == {"error": "not-in-shell"}

    def test_shell_detection_only_accepts_known_platforms(self):
        import mobile_bridge
        st.session_state[mobile_bridge.SHELL_KEY] = "ios"
        assert mobile_bridge.in_mobile_shell() is True
        st.session_state[mobile_bridge.SHELL_KEY] = "<script>"
        assert mobile_bridge.in_mobile_shell() is False

    def test_bridge_js_only_talks_to_shell_origins(self):
        import mobile_bridge
        js = mobile_bridge._request_js("request-location", None, 1000)
        assert "capacitor://localhost" in js and "https://localhost" in js
        assert '"*"' not in js  # never a wildcard target origin

    def test_bridge_js_calls_native_plugins_in_top_level_mode(self):
        """iOS opens MAKU as the main page: the bridge must call the Capacitor
        plugins directly and keep the offline-history key shared with app.js."""
        import mobile_bridge
        js = mobile_bridge._request_js("assessment", {"payload": {}}, 1000)
        assert "window.top.Capacitor" in js and "isNativePlatform" in js
        assert '"maku.assessments.v1"' in js
        from pathlib import Path
        shell_js = (Path(__file__).parent / "mobile" / "www" / "js" / "app.js").read_text(encoding="utf-8")
        assert '"maku.assessments.v1"' in shell_js

    @staticmethod
    def _acme_member(username):
        admin = tenancy.Principal("test.admin", platform_admin=True)
        org_id = tenancy.organization_id_by_name("ACME") or tenancy.create_organization(admin, "ACME")
        tenancy.set_membership(admin, username, org_id, "supervisor")
        return org_id

    def test_device_registration_and_deletion(self):
        import accounts
        import push
        accounts.create_user("phone.user", "Phone-Pass-123")
        acme = self._acme_member("phone.user")
        push.register_device("phone.user", "tok-1", "android", acme)
        push.register_device("phone.user", "tok-1", "android", acme)  # re-registration is idempotent
        assert push._tokens_for_organization(acme) == ["tok-1"]
        accounts.delete_account("phone.user", "Phone-Pass-123")
        assert push._tokens_for_organization(acme) == []

    def test_non_member_cannot_register_for_alerts(self):
        import push
        acme = self._acme_member("someone.else")
        with pytest.raises(tenancy.TenantAccessDenied):
            push.register_device("outsider", "tok-x", "android", acme)

    def test_removed_member_stops_receiving_alerts(self):
        import push
        acme = self._acme_member("leaver")
        push.register_device("leaver", "tok-leaver", "ios", acme)
        assert push._tokens_for_organization(acme) == ["tok-leaver"]
        tenancy.remove_membership(tenancy.Principal("test.admin", True), "leaver", acme)
        assert push._tokens_for_organization(acme) == []

    def test_invalid_device_tokens_rejected(self):
        import push
        with pytest.raises(ValueError):
            push.register_device("u", "", "android", "ACME")
        with pytest.raises(ValueError):
            push.register_device("u", "tok", "windows", "ACME")

    def test_push_disabled_without_credentials_and_never_for_simulated(self, monkeypatch):
        import push
        monkeypatch.delenv("MAKU_FCM_SERVICE_ACCOUNT_FILE", raising=False)
        override = {"safety_override": True, "module": "X", "risk_band": "CRITICAL"}
        assert push.notify_stop_work(override, 1) is False
        monkeypatch.setattr(push, "push_enabled", lambda: True)
        assert push.notify_stop_work({**override, "data_provenance": "SIMULATED"}, 1) is False

    def test_fcm_unregistered_token_is_forgotten(self, monkeypatch):
        import push
        acme = self._acme_member("u")
        push.register_device("u", "dead-token", "ios", acme)
        resp = MagicMock(status_code=404, text='{"error":{"status":"NOT_FOUND","details":[{"errorCode":"UNREGISTERED"}]}}')
        monkeypatch.setattr(push, "_access_token", lambda: "x")
        monkeypatch.setattr(push, "_project_id", lambda: "p")
        with patch("push.requests.post", return_value=resp):
            assert push._send_one("dead-token", "t", "b", {}) is False
        assert push._tokens_for_organization(acme) == []

    def test_site_photos_are_embedded_in_pdf(self):
        import io
        from PIL import Image
        from ui_helpers import _build_report_pdf
        buf = io.BytesIO()
        Image.new("RGB", (64, 48), (200, 30, 30)).save(buf, "JPEG")
        result = calculate_solar_albedo_heat_risk(950, 9, 42, "silicon_pv_panels")
        without = _build_report_pdf(result, "n", ["c"], [], [], "now", "en")
        with_photo = _build_report_pdf(result, "n", ["c"], [], [], "now", "en", photos=[buf.getvalue()])
        assert with_photo[:4] == b"%PDF" and len(with_photo) > len(without)
        assert b"/Subtype /Image" in with_photo

    def test_simulated_results_are_stamped_in_pdf(self):
        from ui_helpers import _build_report_pdf
        result = calculate_solar_albedo_heat_risk(950, 9, 42, "silicon_pv_panels")
        result["data_provenance"] = "SIMULATED"
        pdf = _build_report_pdf(result, "n", ["c"], [], [], "now", "en")
        assert pdf[:4] == b"%PDF"

    def test_streamlit_cors_config_generated_from_domain(self, monkeypatch, tmp_path):
        import configure_streamlit
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.setenv("MAKU_DOMAIN", "maku.ae")
        assert configure_streamlit.main() == 0
        text = (tmp_path / ".streamlit" / "config.toml").read_text()
        assert 'corsAllowedOrigins = ["https://maku.ae"]' in text
        assert '"maku.ae"' in text


class TestDatacenterArcFlashTriage:
    def test_label_first(self):
        from risk_engine import datacenter_arc_flash
        r = datacenter_arc_flash(12.0, 0.48, 20, 0.1)
        assert r["incident_energy_cal"] == 12.0 and r["source"].startswith("Equipment") and not r["study_required"]

    def test_lee_second(self):
        from risk_engine import datacenter_arc_flash
        r = datacenter_arc_flash(None, 0.48, 20, 0.1, 455)
        assert r["incident_energy_cal"] == pytest.approx(2.374, rel=0.001) and r["source"].startswith("Ralph Lee")

    def test_unknown_last(self):
        from risk_engine import datacenter_arc_flash
        r = datacenter_arc_flash(None, 0.48, None, 0.1)
        assert r["incident_energy_cal"] is None and r["study_required"] is True

    def test_init_db_script_runs(self, tmp_path):
        import subprocess, sys, os
        env = {**os.environ, "MAKU_DB_PATH": str(tmp_path / "init.db"), "DATABASE_URL": ""}
        out = subprocess.run([sys.executable, "scripts/init_db.py"], capture_output=True, text=True, env=env)
        assert out.returncode == 0, out.stderr
        import analytics as _analytics
        assert f"Database ready - schema revision {_analytics.SCHEMA_REVISION}" in out.stderr + out.stdout


def test_initial_lang_follows_device_language():
    """Mobile apps pass the device language; the interface must match the
    system permission prompts (App Store guideline 4)."""
    from types import SimpleNamespace
    from i18n import initial_lang, normalize_lang, DEFAULT_LANG

    def fake_st(lang=None, locale=None, accept=None):
        return SimpleNamespace(
            query_params={"lang": lang} if lang else {},
            context=SimpleNamespace(locale=locale, headers={"Accept-Language": accept} if accept else {}),
        )

    assert initial_lang(fake_st(lang="en-GB")) == "en"
    assert initial_lang(fake_st(lang="ar-AE", locale="en-US")) == "ar"
    assert initial_lang(fake_st(locale="de-DE")) == "de"
    assert initial_lang(fake_st(accept="pt-BR,pt;q=0.9,en;q=0.8")) == "pt"
    assert initial_lang(fake_st(lang="xx", locale="ko-KR", accept="ko")) == DEFAULT_LANG
    assert normalize_lang("nb-NO") == "no"
    assert normalize_lang("zh-Hans-CN") == "zh"
    assert normalize_lang(None) is None


def test_ios_permission_prompts_are_localized_for_every_language():
    """Every interface language has translated iOS permission prompts."""
    import glob, os, re
    from i18n import LANGUAGES
    base = os.path.join(os.path.dirname(__file__), "mobile", "native", "ios")
    to_lproj = {"no": "nb", "zh": "zh-Hans"}
    keys = None
    for code in LANGUAGES.values():
        path = os.path.join(base, f"{to_lproj.get(code, code)}.lproj", "InfoPlist.strings")
        assert os.path.exists(path), path
        found = re.findall(r'^"(\w+)" = "(.+)";$', open(path, encoding="utf-8").read(), re.M)
        assert len(found) == 5 and all(v.strip() for _, v in found), path
        keys = keys or {k for k, _ in found}
        assert {k for k, _ in found} == keys, path


def test_android_release_build_is_shrunk_and_obfuscated():
    """Play flags apps under 25% DEX obfuscation; release builds must run R8."""
    import os
    root = os.path.dirname(__file__)
    script = open(os.path.join(root, "mobile", "scripts", "configure-native.mjs"), encoding="utf-8").read()
    assert "minifyEnabled true" in script and "shrinkResources true" in script
    assert "proguard-android-optimize.txt" in script
    assert "@android.webkit.JavascriptInterface" in script
    fastfile = open(os.path.join(root, "mobile", "fastlane", "Fastfile"), encoding="utf-8").read()
    assert "mapping:" in fastfile


def test_login_page_tells_people_without_an_account_how_to_get_access():
    """Store users land on the sign-in page; MAKU has no self sign-up."""
    import os
    import accounts
    src = open(os.path.join(os.path.dirname(__file__), "auth.py"), encoding="utf-8").read()
    assert "No account? Contact us to get access." in src
    assert "accounts.ACCESS_CONTACT_EMAIL" in src
    assert "@" in accounts.ACCESS_CONTACT_EMAIL
