from datetime import timedelta
from django.utils import timezone
from django.db.models import Count, Q
from .models import Disaster, Task, Volunteer, Skill, Coordinator, ResourceLog


def format_duration(td):
    """Format a timedelta into a human-friendly string like '2h 15m' or '1d 4h'."""
    if not td:
        return "—"
    total_seconds = int(td.total_seconds())
    if total_seconds < 0:
        total_seconds = 0
    days = total_seconds // 86400
    hours = (total_seconds % 86400) // 3600
    minutes = (total_seconds % 3600) // 60

    if days > 0:
        return f"{days}d {hours}h"
    if hours > 0:
        return f"{hours}h {minutes}m"
    if minutes > 0:
        return f"{minutes}m"
    return "< 1m"


def get_post_disaster_analysis(status_filter=None, type_filter=None, area_filter=None):
    """
    Computes comprehensive post-disaster operational analysis:
    1. Overall incident operations & turnaround
    2. Area hotspots & recurring needs
    3. Volunteer coordination efficiency (acceptance, expiration, speed)
    4. Skill shortage & demand-supply gap analysis
    5. Incident operation post-mortems with task & resource logs
    """
    disasters_qs = Disaster.objects.select_related('coordinator').prefetch_related(
        'required_skills', 'tasks__volunteer', 'resources'
    ).order_by('-created_at')

    # Apply filters if provided
    if status_filter and status_filter in ['active', 'resolved']:
        disasters_qs = disasters_qs.filter(status=status_filter)
    if type_filter and type_filter in ['flood', 'landslide', 'storm', 'other']:
        disasters_qs = disasters_qs.filter(disaster_type=type_filter)
    if area_filter and area_filter != 'all':
        disasters_qs = disasters_qs.filter(coordinator__area_assigned__iexact=area_filter)

    disasters_list = list(disasters_qs)
    total_disasters_count = len(disasters_list)

    # -------------------------------------------------------------
    # 1. Executive Operations KPI Metrics
    # -------------------------------------------------------------
    resolved_count = sum(1 for d in disasters_list if d.status == 'resolved')
    active_count = sum(1 for d in disasters_list if d.status == 'active')
    completion_rate = round((resolved_count / total_disasters_count * 100), 1) if total_disasters_count > 0 else 0

    total_required_volunteers = sum(d.required_volunteers for d in disasters_list)
    total_accepted_volunteers = sum(d.accepted_count() for d in disasters_list)
    overall_fulfillment_rate = round(
        (total_accepted_volunteers / total_required_volunteers * 100), 1
    ) if total_required_volunteers > 0 else 0

    # Resolution turnaround time (for completed operations)
    resolved_durations = [
        (d.resolved_at - d.created_at)
        for d in disasters_list
        if d.status == 'resolved' and d.resolved_at and d.resolved_at >= d.created_at
    ]
    if resolved_durations:
        avg_res_seconds = sum(td.total_seconds() for td in resolved_durations) / len(resolved_durations)
        avg_resolution_str = format_duration(timedelta(seconds=avg_res_seconds))
    else:
        avg_resolution_str = "—"

    # -------------------------------------------------------------
    # 2. Area Hotspot & Recurring Needs Analysis
    # -------------------------------------------------------------
    area_dict = {}
    for d in disasters_list:
        area_name = d.coordinator.area_assigned.strip() if (d.coordinator and d.coordinator.area_assigned) else "General Area"
        if area_name not in area_dict:
            area_dict[area_name] = {
                'area_name': area_name,
                'total_incidents': 0,
                'resolved_count': 0,
                'active_count': 0,
                'high_severity_count': 0,
                'volunteers_required': 0,
                'volunteers_accepted': 0,
                'type_counts': {},
            }
        rec = area_dict[area_name]
        rec['total_incidents'] += 1
        if d.status == 'resolved':
            rec['resolved_count'] += 1
        else:
            rec['active_count'] += 1
        if d.severity == 'high':
            rec['high_severity_count'] += 1
        rec['volunteers_required'] += d.required_volunteers
        rec['volunteers_accepted'] += d.accepted_count()

        dtype_display = d.get_disaster_type_display()
        rec['type_counts'][dtype_display] = rec['type_counts'].get(dtype_display, 0) + 1

    areas_list = []
    max_area_incidents = max((r['total_incidents'] for r in area_dict.values()), default=1)

    for a_name, r in area_dict.items():
        # Top recurring disaster type in this area
        top_type = max(r['type_counts'].items(), key=lambda x: x[1])[0] if r['type_counts'] else "N/A"
        fulfillment_pct = round((r['volunteers_accepted'] / r['volunteers_required'] * 100), 1) if r['volunteers_required'] > 0 else 100
        # Repeat help indicator: 2 or more incidents marks it as a repeat assistance hotspot
        is_repeat_hotspot = (r['total_incidents'] >= 2)
        # Relative frequency bar width percentage
        frequency_bar_pct = round((r['total_incidents'] / max_area_incidents) * 100)

        # Risk level based on frequency and severity
        if r['total_incidents'] >= 3 or r['high_severity_count'] >= 2:
            risk_tier = 'High Risk'
            risk_badge = 'badge-alert'
        elif r['total_incidents'] >= 2:
            risk_tier = 'Moderate Risk'
            risk_badge = 'badge-caution'
        else:
            risk_tier = 'Standard'
            risk_badge = 'badge-muted'

        areas_list.append({
            'area_name': a_name,
            'total_incidents': r['total_incidents'],
            'resolved_count': r['resolved_count'],
            'active_count': r['active_count'],
            'high_severity_count': r['high_severity_count'],
            'volunteers_required': r['volunteers_required'],
            'volunteers_accepted': r['volunteers_accepted'],
            'fulfillment_pct': fulfillment_pct,
            'is_repeat_hotspot': is_repeat_hotspot,
            'top_type': top_type,
            'type_breakdown': [{'type': k, 'count': v} for k, v in sorted(r['type_counts'].items(), key=lambda x: -x[1])],
            'frequency_bar_pct': frequency_bar_pct,
            'risk_tier': risk_tier,
            'risk_badge': risk_badge,
        })

    # Sort areas by total incidents descending (hotspots first), then high severity
    areas_list.sort(key=lambda x: (-x['total_incidents'], -x['high_severity_count'], x['area_name']))
    repeat_hotspots_count = sum(1 for a in areas_list if a['is_repeat_hotspot'])

    # -------------------------------------------------------------
    # 3. Volunteer Coordination Efficacy Analysis
    # -------------------------------------------------------------
    matching_disaster_ids = [d.id for d in disasters_list]
    tasks_qs = Task.objects.filter(disaster_id__in=matching_disaster_ids).select_related('volunteer')
    total_tasks = tasks_qs.count()

    accepted_tasks = tasks_qs.filter(response='accepted').count()
    rejected_tasks = tasks_qs.filter(response='rejected').count()
    expired_tasks = tasks_qs.filter(response='expired').count()
    pending_tasks = tasks_qs.filter(response='pending').count()

    total_decided = accepted_tasks + rejected_tasks + expired_tasks
    acceptance_rate = round((accepted_tasks / total_decided * 100), 1) if total_decided > 0 else 0
    rejection_rate = round((rejected_tasks / total_decided * 100), 1) if total_decided > 0 else 0
    expiration_rate = round((expired_tasks / total_decided * 100), 1) if total_decided > 0 else 0

    # Volunteer response speed (from assigned_at to responded_at)
    response_speed_durations = [
        (t.responded_at - t.assigned_at)
        for t in tasks_qs
        if t.responded_at and t.responded_at >= t.assigned_at and t.response in ['accepted', 'rejected']
    ]
    if response_speed_durations:
        avg_resp_seconds = sum(td.total_seconds() for td in response_speed_durations) / len(response_speed_durations)
        avg_resp_str = format_duration(timedelta(seconds=avg_resp_seconds))
    else:
        avg_resp_str = "—"

    # Fully vs partially staffed operations
    fully_staffed_count = sum(1 for d in disasters_list if d.is_fully_staffed())
    partially_staffed_count = sum(1 for d in disasters_list if 0 < d.accepted_count() < d.required_volunteers)
    unstaffed_count = sum(1 for d in disasters_list if d.accepted_count() == 0)

    # Coordination assessment score
    if acceptance_rate >= 75 and expiration_rate <= 15:
        coordination_rating = "Excellent"
        coordination_color = "#10B981"
        coordination_summary = "High volunteer responsiveness with minimal task expiration."
    elif acceptance_rate >= 50:
        coordination_rating = "Moderate"
        coordination_color = "#3B82F6"
        coordination_summary = "Acceptable responsiveness; consider expanding the volunteer notification pool."
    elif total_tasks == 0:
        coordination_rating = "No Task Data"
        coordination_color = "#64748B"
        coordination_summary = "No volunteer assignment tasks logged for selected criteria."
    else:
        coordination_rating = "Needs Attention"
        coordination_color = "#EF4444"
        coordination_summary = "Frequent task expirations or rejections observed. Review volunteer coverage."

    coordination_metrics = {
        'total_tasks': total_tasks,
        'accepted_tasks': accepted_tasks,
        'rejected_tasks': rejected_tasks,
        'expired_tasks': expired_tasks,
        'pending_tasks': pending_tasks,
        'acceptance_rate': acceptance_rate,
        'rejection_rate': rejection_rate,
        'expiration_rate': expiration_rate,
        'avg_response_speed': avg_resp_str,
        'fully_staffed_count': fully_staffed_count,
        'partially_staffed_count': partially_staffed_count,
        'unstaffed_count': unstaffed_count,
        'coordination_rating': coordination_rating,
        'coordination_color': coordination_color,
        'coordination_summary': coordination_summary,
    }

    # -------------------------------------------------------------
    # 4. Skill Shortage & Demand Gap Analysis
    # -------------------------------------------------------------
    all_skills = list(Skill.objects.all().order_by('name'))
    # Available verified volunteers counts per skill
    volunteer_skill_counts = {
        item['skills']: item['count']
        for item in Volunteer.objects.filter(is_verified=True, status='available').values('skills').annotate(count=Count('id'))
        if item['skills'] is not None
    }
    # Total verified volunteers counts per skill (including currently unavailable)
    total_vol_skill_counts = {
        item['skills']: item['count']
        for item in Volunteer.objects.filter(is_verified=True).values('skills').annotate(count=Count('id'))
        if item['skills'] is not None
    }

    skill_analysis_list = []
    total_shortages_detected = 0

    for skill in all_skills:
        # Disasters requiring this skill
        disasters_with_skill = [d for d in disasters_list if skill in d.required_skills.all()]
        times_demanded = len(disasters_with_skill)
        volunteers_needed_for_skill = sum(d.required_volunteers for d in disasters_with_skill)

        # Supply of volunteers with this skill
        available_supply = volunteer_skill_counts.get(skill.id, 0)
        total_registered = total_vol_skill_counts.get(skill.id, 0)

        # Tasks outcome for disasters demanding this skill
        skill_disaster_ids = [d.id for d in disasters_with_skill]
        skill_tasks = tasks_qs.filter(disaster_id__in=skill_disaster_ids)
        skill_accepted_tasks = skill_tasks.filter(response='accepted').count()
        skill_expired_tasks = skill_tasks.filter(response='expired').count()

        # Deficit calculation
        shortage_gap = max(0, volunteers_needed_for_skill - available_supply) if times_demanded > 0 else 0

        if times_demanded > 0 and available_supply == 0:
            status_label = "Critical Shortage"
            status_badge = "badge-alert"
            total_shortages_detected += 1
            severity_order = 1
        elif times_demanded > 0 and available_supply < volunteers_needed_for_skill:
            status_label = "Moderate Deficit"
            status_badge = "badge-caution"
            total_shortages_detected += 1
            severity_order = 2
        elif times_demanded > 0:
            status_label = "Sufficient"
            status_badge = "badge-primary"
            severity_order = 3
        else:
            status_label = "No Demand"
            status_badge = "badge-muted"
            severity_order = 4

        skill_analysis_list.append({
            'skill_id': skill.id,
            'skill_name': skill.name,
            'times_demanded': times_demanded,
            'volunteers_needed': volunteers_needed_for_skill,
            'available_supply': available_supply,
            'total_registered': total_registered,
            'shortage_gap': shortage_gap,
            'status_label': status_label,
            'status_badge': status_badge,
            'accepted_tasks': skill_accepted_tasks,
            'expired_tasks': skill_expired_tasks,
            'severity_order': severity_order,
        })

    # Sort skills by severity order (Critical Shortage first), then times demanded descending
    skill_analysis_list.sort(key=lambda x: (x['severity_order'], -x['times_demanded'], x['skill_name']))

    # -------------------------------------------------------------
    # 5. Incident Operations Registry & Post-Mortem Detailed Records
    # -------------------------------------------------------------
    operations_registry = []
    for d in disasters_list:
        accepted_cnt = d.accepted_count()
        req_cnt = d.required_volunteers
        fulfillment_pct = min(100, round((accepted_cnt / req_cnt * 100))) if req_cnt > 0 else 100

        # Duration
        if d.status == 'resolved' and d.resolved_at:
            dur = format_duration(d.resolved_at - d.created_at)
            status_badge = 'badge-success'
            status_display = 'Resolved'
        else:
            dur = f"Active ({format_duration(timezone.now() - d.created_at)})"
            status_badge = 'badge-primary'
            status_display = 'Active'

        d_tasks = list(d.tasks.all())
        t_accepted = sum(1 for t in d_tasks if t.response == 'accepted')
        t_rejected = sum(1 for t in d_tasks if t.response == 'rejected')
        t_expired = sum(1 for t in d_tasks if t.response == 'expired')
        t_pending = sum(1 for t in d_tasks if t.response == 'pending')

        resource_items = list(d.resources.all()[:5])

        operations_registry.append({
            'disaster': d,
            'id': d.id,
            'type_display': d.get_disaster_type_display(),
            'description': d.description,
            'area': d.coordinator.area_assigned if (d.coordinator and d.coordinator.area_assigned) else 'General',
            'coordinator_name': d.coordinator.full_name if d.coordinator else 'System',
            'severity': d.severity,
            'severity_display': d.get_severity_display(),
            'status': d.status,
            'status_display': status_display,
            'status_badge': status_badge,
            'created_at': d.created_at,
            'resolved_at': d.resolved_at,
            'duration_str': dur,
            'required_volunteers': req_cnt,
            'accepted_volunteers': accepted_cnt,
            'fulfillment_pct': fulfillment_pct,
            'is_fully_staffed': d.is_fully_staffed(),
            'required_skills': list(d.required_skills.all()),
            'tasks_breakdown': {
                'accepted': t_accepted,
                'rejected': t_rejected,
                'expired': t_expired,
                'pending': t_pending,
                'total': len(d_tasks),
            },
            'task_list': d_tasks,
            'resources': resource_items,
            'resource_count': len(resource_items),
        })

    # Filter skills into shortage vs sufficient
    shortage_skills = [s for s in skill_analysis_list if s['status_label'] in ['Critical Shortage', 'Moderate Deficit']]
    sufficient_skills = [s for s in skill_analysis_list if s['status_label'] not in ['Critical Shortage', 'Moderate Deficit']]

    # Synthesize plain-English executive insights
    hotspot_insight = {}
    if repeat_hotspots_count > 0 and areas_list:
        top_area = areas_list[0]
        hotspot_insight = {
            'level': 'alert',
            'icon': '📍',
            'title': 'Repeat Disaster Hotspot',
            'headline': f"{top_area['area_name']} is the #1 repeat emergency area",
            'detail': f"{top_area['total_incidents']} operations logged ({top_area['top_type']}). Volunteer staffing is currently at {top_area['fulfillment_pct']}%.",
            'recommendation': f"Pre-position emergency kits and maintain standby teams in {top_area['area_name']}."
        }
    else:
        hotspot_insight = {
            'level': 'safe',
            'icon': '📍',
            'title': 'Geographic Distribution',
            'headline': "No repeat disaster hotspots detected",
            'detail': "Incidents are geographically distributed without concentrated multi-incident clustering.",
            'recommendation': "Continue standard regional monitoring and coordinator readiness."
        }

    coordination_insight = {
        'level': 'caution' if coordination_metrics['expiration_rate'] > 20 else 'safe',
        'icon': '🤝',
        'title': 'Volunteer Coordination Health',
        'headline': f"{coordination_metrics['acceptance_rate']}% volunteer task acceptance rate",
        'detail': f"Avg volunteer response speed is {coordination_metrics['avg_response_speed']}. {coordination_metrics['expired_tasks']} task(s) expired without answer.",
        'recommendation': "Expand localized volunteer notification pools to curb task expirations." if coordination_metrics['expired_tasks'] > 0 else "Volunteer mobilization speed is currently optimal."
    }

    critical_names = [s['skill_name'] for s in shortage_skills if s['status_label'] == 'Critical Shortage']
    moderate_names = [s['skill_name'] for s in shortage_skills if s['status_label'] == 'Moderate Deficit']
    skill_names_short = critical_names or moderate_names

    if total_shortages_detected > 0:
        skill_insight = {
            'level': 'alert',
            'icon': '🛠️',
            'title': 'Volunteer Skill Bottleneck',
            'headline': f"Shortage in: {', '.join(skill_names_short[:2])}",
            'detail': f"{total_shortages_detected} specialized skill deficit(s) identified during operations.",
            'recommendation': f"Prioritize recruiting and certifying volunteers with: {', '.join(skill_names_short[:3])}."
        }
    else:
        skill_insight = {
            'level': 'safe',
            'icon': '🛠️',
            'title': 'Skill Coverage',
            'headline': "All requested skills are sufficiently staffed",
            'detail': "Verified volunteer pool has sufficient supply for all disaster needs.",
            'recommendation': "Maintain active status of current volunteer skills and certifications."
        }

    executive_insights = [hotspot_insight, coordination_insight, skill_insight]

    # Available areas for filter dropdown
    all_areas = sorted(list(set(
        c.area_assigned.strip()
        for c in Coordinator.objects.exclude(area_assigned='')
        if c.area_assigned
    )))

    return {
        'total_disasters_count': total_disasters_count,
        'resolved_count': resolved_count,
        'active_count': active_count,
        'completion_rate': completion_rate,
        'total_required_volunteers': total_required_volunteers,
        'total_accepted_volunteers': total_accepted_volunteers,
        'overall_fulfillment_rate': overall_fulfillment_rate,
        'avg_resolution_str': avg_resolution_str,
        'areas_list': areas_list,
        'repeat_hotspots_count': repeat_hotspots_count,
        'coordination_metrics': coordination_metrics,
        'skill_analysis_list': skill_analysis_list,
        'shortage_skills': shortage_skills,
        'sufficient_skills': sufficient_skills,
        'total_shortages_detected': total_shortages_detected,
        'operations_registry': operations_registry,
        'executive_insights': executive_insights,
        'all_areas': all_areas,
        'selected_status': status_filter or 'all',
        'selected_type': type_filter or 'all',
        'selected_area': area_filter or 'all',
    }
