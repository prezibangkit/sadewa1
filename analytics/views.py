import json
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework import status
from django.http import HttpResponse
from django.shortcuts import render
from django.contrib.auth.decorators import login_required
from django.views.decorators.csrf import ensure_csrf_cookie
from django.core.exceptions import ValidationError
from access.permissions import can_view, can_do, get_role_view_permission
from rooms.models import Building
from .models import AnalyticsSetting, DISPLAY_CARD_CATALOG, DISPLAY_CHART_CATALOG
from .services import calculate_analytics_summary, get_occupancy_report_data
from .export_utils import (
    generate_occupancy_excel,
    generate_occupancy_pdf,
    build_occupancy_export_filename,
)


def _user_can_view_occupancy(user):
    if not user or not user.is_authenticated:
        return False
    is_admin = user.is_superuser or str(getattr(user, 'role', '')).lower() == 'admin'
    return is_admin or can_view(user, 'menubar_kamar') or can_view(user, 'dashboard')


class AnalyticsSummaryAPIView(APIView):
    """
    Endpoint ringkasan Diagram Keseluruhan (PRD Bab 5 & 21.2).
    Mengembalikan data agregasi server untuk Chart.js di web & Display,
    disaring menurut role dan izin pengguna yang mengakses.
    Mendukung filter periode tanggal (start_date, end_date), gedung (building_id), dan tipe kamar (room_type).
    """
    permission_classes = [AllowAny]

    def get(self, request):
        user = request.user if request.user.is_authenticated else None
        role_param = request.query_params.get('role') or request.query_params.get('scope')

        if user:
            is_admin = user.is_superuser or str(getattr(user, 'role', '')).lower() == 'admin'
            can_occupancy = is_admin or can_view(user, 'menubar_kamar') or can_view(user, 'dashboard')
            can_maintenance = is_admin or can_view(user, 'menubar_pemeliharaan') or can_view(user, 'damage_report')
            can_revenue = is_admin or can_view(user, 'menubar_keuangan') or can_view(user, 'invoices')
            can_attendance = is_admin or can_view(user, 'attendance') or can_view(user, 'attendance_recap')
        elif role_param and role_param.lower() != 'global':
            r = role_param
            is_admin = str(r).lower() == 'admin'
            can_occupancy = is_admin or get_role_view_permission(r, 'menubar_kamar') or get_role_view_permission(r, 'dashboard')
            can_maintenance = is_admin or get_role_view_permission(r, 'menubar_pemeliharaan') or get_role_view_permission(r, 'damage_report')
            can_revenue = is_admin or get_role_view_permission(r, 'menubar_keuangan') or get_role_view_permission(r, 'invoices')
            can_attendance = is_admin or get_role_view_permission(r, 'attendance') or get_role_view_permission(r, 'attendance_recap')
        else:
            # Default display layar umum tanpa login
            can_occupancy = True
            can_maintenance = True
            can_revenue = False  # Data keuangan bersifat privat
            can_attendance = True

        start_date = request.query_params.get('start_date')
        end_date = request.query_params.get('end_date')
        building_id = request.query_params.get('building_id')
        room_type = request.query_params.get('room_type')

        try:
            data = calculate_analytics_summary(
                user_can_view_revenue=can_revenue,
                user_can_view_occupancy=can_occupancy,
                user_can_view_maintenance=can_maintenance,
                user_can_view_attendance=can_attendance,
                start_date=start_date,
                end_date=end_date,
                building_id=building_id,
                room_type=room_type,
            )
        except ValueError as ve:
            return Response({'error': str(ve)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(data)


class AnalyticsSettingsAPIView(APIView):
    """
    Pengaturan Diagram Analytics (Target okupansi, target pendapatan, rentang).
    Aturan B15: Semua role boleh membaca, pengguna berwenang (Admin/Petugas berizin RBAC) boleh mengubah.
    Mendukung metode PUT dan POST.
    """
    permission_classes = [IsAuthenticated]

    def _can_edit(self, user):
        if not user or not user.is_authenticated:
            return False
        return (
            getattr(user, 'is_superuser', False) or
            getattr(user, 'role', '') == 'Admin' or
            can_do(user, 'tbl_analytics', 'edit') or
            can_do(user, 'analytics', 'edit')
        )

    def get(self, request):
        setting = AnalyticsSetting.get_settings()
        return Response({
            'target_occupancy': setting.target_occupancy,
            'target_revenue': float(setting.target_revenue),
            'trend_range': setting.trend_range,
            'display_cards': setting.get_display_cards_map(),
            'display_charts': setting.get_display_charts_map(),
            'updated_at': setting.updated_at,
        })

    def put(self, request):
        if not self._can_edit(request.user):
            return Response(
                {'error': 'Akses Ditolak: Anda tidak memiliki izin untuk mengubah pengaturan Diagram & Target.'},
                status=status.HTTP_403_FORBIDDEN
            )

        setting = AnalyticsSetting.get_settings()
        target_occ = request.data.get('target_occupancy')
        target_rev = request.data.get('target_revenue')
        trend_range = request.data.get('trend_range')
        display_cards = request.data.get('display_cards')
        display_charts = request.data.get('display_charts')

        if target_occ is not None and str(target_occ).strip() != '':
            try:
                setting.target_occupancy = int(target_occ)
            except (ValueError, TypeError):
                return Response({'error': 'Target okupansi harus berupa angka bulat antara 1% - 100%.'}, status=status.HTTP_400_BAD_REQUEST)

        if target_rev is not None and str(target_rev).strip() != '':
            try:
                setting.target_revenue = float(target_rev)
            except (ValueError, TypeError):
                return Response({'error': 'Target pendapatan harus berupa angka valid.'}, status=status.HTTP_400_BAD_REQUEST)

        if trend_range is not None and str(trend_range).strip() != '':
            try:
                setting.trend_range = int(trend_range)
            except (ValueError, TypeError):
                return Response({'error': 'Rentang tren harus 3, 6, atau 12 bulan.'}, status=status.HTTP_400_BAD_REQUEST)

        if display_cards is not None:
            if not isinstance(display_cards, dict):
                return Response({'error': 'Format pengaturan kartu Display tidak valid.'}, status=status.HTTP_400_BAD_REQUEST)
            merged_cards = setting.get_display_cards_map()
            for key in list(merged_cards.keys()):
                if key in display_cards:
                    val = display_cards[key]
                    if isinstance(val, str):
                        merged_cards[key] = val.strip().lower() in ('1', 'true', 'yes', 'on')
                    else:
                        merged_cards[key] = bool(val)
            setting.display_cards = merged_cards

        if display_charts is not None:
            if not isinstance(display_charts, dict):
                return Response({'error': 'Format pengaturan diagram Display tidak valid.'}, status=status.HTTP_400_BAD_REQUEST)
            merged_charts = setting.get_display_charts_map()
            for key in list(merged_charts.keys()):
                if key in display_charts:
                    val = display_charts[key]
                    if isinstance(val, str):
                        merged_charts[key] = val.strip().lower() in ('1', 'true', 'yes', 'on')
                    else:
                        merged_charts[key] = bool(val)
            setting.display_charts = merged_charts

        setting.updated_by = request.user

        try:
            setting.save()
            return Response({
                'success': True,
                'message': 'Pengaturan Diagram & Target berhasil disimpan di server.',
                'target_occupancy': setting.target_occupancy,
                'target_revenue': float(setting.target_revenue),
                'trend_range': setting.trend_range,
                'display_cards': setting.get_display_cards_map(),
                'display_charts': setting.get_display_charts_map(),
            })
        except ValidationError as ve:
            err_msg = ' '.join([' '.join(msgs) if isinstance(msgs, list) else str(msgs) for msgs in ve.message_dict.values()]) if hasattr(ve, 'message_dict') else str(ve)
            return Response({'error': err_msg}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)

    def post(self, request):
        """Menerima submit form baik PUT maupun POST."""
        return self.put(request)


@login_required
def export_occupancy_excel_view(request):
    """
    Export Laporan Analytics Okupansi Asrama ke format Excel (.xlsx) sesuai filter periode tanggal,
    gedung, dan tipe kamar yang sedang aktif.
    """
    if not _user_can_view_occupancy(request.user):
        return HttpResponse(
            'Akses Ditolak: Anda tidak memiliki izin untuk mengunduh laporan okupansi.',
            status=403,
            content_type='text/plain; charset=utf-8',
        )

    start_date = request.GET.get('start_date')
    end_date = request.GET.get('end_date')
    building_id = request.GET.get('building_id')
    room_type = request.GET.get('room_type')

    try:
        report_data = get_occupancy_report_data(
            start_date=start_date,
            end_date=end_date,
            building_id=building_id,
            room_type=room_type,
            include_details=True,
        )
    except ValueError as ve:
        return HttpResponse(str(ve), status=400, content_type='text/plain; charset=utf-8')

    xlsx_bytes = generate_occupancy_excel(report_data)
    filename = build_occupancy_export_filename(report_data, 'xlsx')

    response = HttpResponse(
        xlsx_bytes,
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


@login_required
def export_occupancy_pdf_view(request):
    """
    Export Laporan Analytics Okupansi Asrama ke format PDF (.pdf) sesuai filter periode tanggal,
    gedung, dan tipe kamar yang sedang aktif.
    """
    if not _user_can_view_occupancy(request.user):
        return HttpResponse(
            'Akses Ditolak: Anda tidak memiliki izin untuk mengunduh laporan okupansi.',
            status=403,
            content_type='text/plain; charset=utf-8',
        )

    start_date = request.GET.get('start_date')
    end_date = request.GET.get('end_date')
    building_id = request.GET.get('building_id')
    room_type = request.GET.get('room_type')

    try:
        report_data = get_occupancy_report_data(
            start_date=start_date,
            end_date=end_date,
            building_id=building_id,
            room_type=room_type,
            include_details=True,
        )
    except ValueError as ve:
        return HttpResponse(str(ve), status=400, content_type='text/plain; charset=utf-8')

    pdf_bytes = generate_occupancy_pdf(report_data)
    filename = build_occupancy_export_filename(report_data, 'pdf')

    response = HttpResponse(pdf_bytes, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


@login_required
@ensure_csrf_cookie
def analytics_page_view(request):
    """
    Tampilan halaman Diagram Keseluruhan web.
    Menampilkan kartu KPI dan diagram sesuai izin role pengguna saat ini.
    """
    user = request.user
    is_admin = user.is_superuser or str(getattr(user, 'role', '')).lower() == 'admin'
    can_edit = (
        is_admin or
        can_do(user, 'tbl_analytics', 'edit') or
        can_do(user, 'analytics', 'edit')
    )
    can_occupancy = _user_can_view_occupancy(user)
    can_maintenance = (
        is_admin or
        can_view(user, 'menubar_pemeliharaan') or
        can_view(user, 'damage_report')
    )
    can_revenue = (
        is_admin or
        can_view(user, 'menubar_keuangan') or
        can_view(user, 'invoices')
    )
    can_attendance = (
        is_admin or
        can_view(user, 'attendance') or
        can_view(user, 'attendance_recap')
    )
    setting = AnalyticsSetting.get_settings()
    visible_buildings = Building.objects.filter(visible=True, is_asrama=True).order_by('order', 'name')
    display_cards_map = setting.get_display_cards_map()
    display_charts_map = setting.get_display_charts_map()

    group_perms = {
        'occupancy': can_occupancy,
        'maintenance': can_maintenance,
        'revenue': can_revenue,
        'attendance': can_attendance,
    }
    display_card_items = [
        {**item, 'checked': display_cards_map.get(item['key'], True)}
        for item in DISPLAY_CARD_CATALOG
        if is_admin or group_perms.get(item['group'], False)
    ]
    display_chart_items = [
        {**item, 'checked': display_charts_map.get(item['key'], True)}
        for item in DISPLAY_CHART_CATALOG
        if is_admin or group_perms.get(item['group'], False)
    ]

    return render(request, 'analytics/diagram.html', {
        'can_edit': can_edit,
        'is_admin': can_edit,
        'can_occupancy': can_occupancy,
        'can_maintenance': can_maintenance,
        'can_revenue': can_revenue,
        'can_attendance': can_attendance,
        'setting': setting,
        'user_role': getattr(user, 'role', ''),
        'visible_buildings': visible_buildings,
        'filter_start_date': request.GET.get('start_date', ''),
        'filter_end_date': request.GET.get('end_date', ''),
        'filter_building_id': request.GET.get('building_id', ''),
        'filter_room_type': request.GET.get('room_type', ''),
        'display_card_items': display_card_items,
        'display_chart_items': display_chart_items,
        'display_cards_map': display_cards_map,
        'display_charts_map': display_charts_map,
        'display_cards_json': json.dumps(display_cards_map),
        'display_charts_json': json.dumps(display_charts_map),
    })
