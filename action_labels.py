"""Friendly display names for Star Citizen actions on the stick maps.

LABELS holds curated names for known actions — edit freely, it's just a dict.
Anything not listed falls through pattern rules (targeting cycles, +/- pairs,
toggles), then a generic prettifier, so new bindings always render something sane.
"""
import re

LABELS = {
    # -- flight ----------------------------------------------------------
    'v_pitch': 'Pitch',
    'v_yaw': 'Yaw',
    'v_roll': 'Roll',
    'v_strafe_lateral': 'Strafe Left/Right',
    'v_strafe_longitudinal': 'Strafe Fwd/Back',
    'v_strafe_vertical': 'Strafe Up/Down',
    'v_afterburner': 'Afterburner',
    'v_space_brake': 'Space Brake',
    'v_accel_range_abs': 'Accel Limiter',
    'v_ifcs_speed_limiter_increment': 'Speed Limiter +',
    'v_ifcs_speed_limiter_decrement': 'Speed Limiter -',
    'v_ifcs_speed_limiter_up': 'Speed Limiter Up',
    'v_ifcs_speed_limiter_down': 'Speed Limiter Down',
    'v_ifcs_throttle_swap_mode': 'Enable Cruise Control',
    'v_ifcs_vector_decoupling_toggle': 'Decoupled Mode',
    'v_master_mode_cycle': 'NAV / SCM Mode',
    'v_transform_cycle': 'Cycle Configuration',
    'v_vtol_toggle': 'VTOL',
    'v_autoland': 'Autoland',
    'v_toggle_landing_system': 'Landing Gear',
    'v_atc_request': 'Request Landing (ATC)',
    'v_toggle_docking_request': 'Request Docking',
    'v_dock_toggle_view': 'Docking View',
    'v_toggle_qdrive_engagement': 'Quantum Drive',
    'v_toggle_jump_request': 'Request Jump',
    'v_flightready': 'Flight Ready',

    # -- targeting -------------------------------------------------------
    'v_target_cycle_hostile_fwd': 'Target Hostile - Next',
    'v_target_cycle_hostile_back': 'Target Hostile - Prev',
    'v_target_cycle_hostile_reset': 'Target Hostile - Reset',
    'v_target_cycle_all_fwd': 'Target All - Next',
    'v_target_cycle_all_back': 'Target All - Prev',
    'v_target_cycle_attacker_reset': 'Target Attacker - Closest',
    'v_target_cycle_in_view_reset': 'Target Under Reticle',
    'v_target_cycle_subitem_fwd': 'Subtarget - Next',
    'v_target_cycle_subitem_back': 'Subtarget - Prev',
    'v_target_cycle_subitem_reset': 'Subtarget - Reset',

    # -- weapons / defensive --------------------------------------------
    'v_weapon_preset_fire_guns0': 'Fire Group 1',
    'v_weapon_preset_fire_guns1': 'Fire Group 2',
    'v_weapon_preset_fire_guns2': 'Fire Group 3',
    'v_weapon_preset_attack': 'Fire Attack Preset',
    'v_weapon_launch_missile': 'Fire Missile',
    'v_toggle_missile_mode': 'Missile Mode',
    'v_weapon_cycle_missile_fwd': 'Missile Type - Next',
    'v_weapon_cycle_missile_back': 'Missile Type - Prev',
    'v_weapon_increase_max_missiles': 'Missiles Armed +',
    'v_weapon_decrease_max_missiles': 'Missiles Armed -',
    'v_weapon_gimbals_state_toggle': 'Gimbal Mode',
    'v_weapon_staggered_fire_toggle': 'Staggered Fire',
    'v_weapon_pip_toggle_lead_lag': 'PIP Lead/Lag',
    'v_weapon_countermeasure_decoy_launch': 'Launch Decoy',
    'v_weapon_countermeasure_decoy_launch_panic': 'Decoy Panic Burst',
    'v_weapon_countermeasure_decoy_burst_increase': 'Decoy Burst +',
    'v_weapon_countermeasure_decoy_burst_decrease': 'Decoy Burst -',
    'v_weapon_countermeasure_noise_launch': 'Launch Noise',

    # -- power / systems -------------------------------------------------
    'v_power_set_on': 'Power On',
    'v_power_set_off': 'Power Off',
    'v_power_toggle_shields': 'Shields Power',
    'v_power_toggle_thrusters': 'Thrusters Power',
    'v_power_toggle_weapons': 'Weapons Power',
    'v_lights': 'Lights',
    'v_light_amplification_toggle': 'Toggle Light Amp',
    'v_view_look_behind': 'Look Behind',
    'v_ads_toggle': 'Aim-Down Zoom',
    'v_ads_stable_max_zoom_hold': 'Zoom (Hold)',

    # -- scanning / mining / radar --------------------------------------
    'v_toggle_scan_mode': 'Scan Mode',
    'v_scanning_trigger_scan': 'Scan',
    'v_inc_scan_focus_level': 'Scan Focus +',
    'v_dec_scan_focus_level': 'Scan Focus -',
    'v_invoke_ping': 'Ping',
    'v_toggle_mining_mode': 'Mining Mode',
    'v_toggle_mining_laser_fire': 'Mining Laser',
    'v_toggle_mining_laser_type': 'Mining Laser Type',
    'v_increase_mining_throttle': 'Mining Power +',
    'v_decrease_mining_throttle': 'Mining Power -',

    # -- doors / vehicle / misc -----------------------------------------
    'v_open_all_doors': 'Open Doors',
    'v_close_all_doors': 'Close Doors',
    'v_lock_all_doors': 'Lock Doors',
    'v_unlock_all_doors': 'Unlock Doors',
    'v_horn': 'Horn',
    'v_boost': 'Boost',
    'v_brake': 'Brake',
    'v_move': 'Drive Fwd/Back',
    'turret_pitch': 'Turret Pitch',
    'turret_yaw': 'Turret Yaw',
    'headtrack_enabled': 'Headtracking',
    'respawn': 'Respawn',
}

_STRIP_PREFIX = re.compile(r'^(v_|pl_|ui_|foip_|mobiglas_)')


def label_for(action):
    """Curated name, else pattern rules, else generic prettifier."""
    if action in LABELS:
        return LABELS[action]
    name = _STRIP_PREFIX.sub('', action)

    m = re.match(r'^target_cycle_(\w+?)_(fwd|back|reset)$', name)
    if m:
        what = m.group(1).replace('_', ' ').title()
        return f'Target {what} - ' + {'fwd': 'Next', 'back': 'Prev', 'reset': 'Reset'}[m.group(2)]

    m = re.match(r'^(.*)_(increase|increment|up)$', name)
    if m:
        return _words(m.group(1)) + ' +'
    m = re.match(r'^(.*)_(decrease|decrement|down)$', name)
    if m:
        return _words(m.group(1)) + ' -'

    m = re.match(r'^toggle_(.*)$', name) or re.match(r'^(.*)_toggle$', name)
    if m:
        return _words(m.group(1))

    return _words(name)


def _words(fragment):
    return fragment.replace('_', ' ').strip().title()
