from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework import status
from django.shortcuts import render
from django.contrib.auth.decorators import login_required
from django.views.decorators.csrf import ensure_csrf_cookie
from django.core.exceptions import ValidationError
from access.permissions import (
    can_view,
    can_do,
    get_role_view_permission,
    build_permission_cache,
    get_request_permission_cache,
)
from .models import AnalyticsSetting
from .services import calculate_analytics_summary


class AnalyticsSummaryAPIView(APIView):
    """
    Endpoint ringkasan Diagram Keseluruhan (PRD Bab 5 & 21.2).
    Mengembalikan data agregasi server untuk Chart.js di web & Display,
    disaring menurut role dan izin pengguna yang mengakses.
    """
    permission_classes = [AllowAny]

    def get(self, request):
        user = request.user if request.user.is_authenticated else None
        role_param = request.query_params.get('role') or request.query_params.get('scope')

        if user:
            is_admin = user.is_superuser or str(getattr(user, 'role', '')).lower() == 'admin'
            cache = None if is_admin else get_request_permission_cache(request, user)
            can_occupancy = is_admin or can_view(user, 'menubar_kamar', cache=cache) or can_view(user, 'dashboard', cache=cache)
            can_maintenance = is_admin or can_view(user, 'menubar_pemeliharaan', cache=cache) or can_view(user, 'damage_report', cache=cache)
            can_revenue = is_admin or can_view(user, 'menubar_keuangan', cache=cache) or can_view(user, 'invoices', cache=cache)
            can_attendance = is_admin or (can_view(user, 'menubar_presensi', cache=cache) and can_view(user, 'attendance', cache=cache))
        elif role_param and role_param.lower() != 'global':
            r = role_param
            is_admin = str(r).lower() == 'admin'
            cache = None if is_admin else build_permission_cache(roles=[r])
            can_occupancy = is_admin or get_role_view_permission(r, 'menubar_kamar', cache=cache) or get_role_view_permission(r, 'dashboard', cache=cache)
            can_maintenance = is_admin or get_role_view_permission(r, 'menubar_pemeliharaan', cache=cache) or get_role_view_permission(r, 'damage_report', cache=cache)
            can_revenue = is_admin or get_role_view_permission(r, 'menubar_keuangan', cache=cache) or get_role_view_permission(r, 'invoices', cache=cache)
            can_attendance = is_admin or (get_role_view_permission(r, 'menubar_presensi', cache=cache) and get_role_view_permission(r, 'attendance', cache=cache))
        else:
            # Default display layar umum tanpa login
            can_occupancy = True
            can_maintenance = True
            can_revenue = False  # Data keuangan bersifat privat
            can_attendance = True

        data = calculate_analytics_summary(
            user_can_view_revenue=can_revenue,
            user_can_view_occupancy=can_occupancy,
            user_can_view_maintenance=can_maintenance,
            user_can_view_attendance=can_attendance,
        )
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

        setting.updated_by = request.user

        try:
            setting.save()
            return Response({
                'success': True,
                'message': 'Pengaturan Diagram & Target berhasil disimpan di server.',
                'target_occupancy': setting.target_occupancy,
                'target_revenue': float(setting.target_revenue),
                'trend_range': setting.trend_range,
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
@ensure_csrf_cookie
def analytics_page_view(request):
    """
    Tampilan halaman Diagram Keseluruhan web.
    Menampilkan kartu KPI dan diagram sesuai izin role pengguna saat ini.
    """
    user = request.user
    is_admin = user.is_superuser or str(getattr(user, 'role', '')).lower() == 'admin'
    cache = None if is_admin else get_request_permission_cache(request, user)
    can_edit = (
        is_admin or
        can_do(user, 'tbl_analytics', 'edit', cache=cache) or
        can_do(user, 'analytics', 'edit', cache=cache)
    )
    can_occupancy = (
        is_admin or
        can_view(user, 'menubar_kamar', cache=cache) or
        can_view(user, 'dashboard', cache=cache)
    )
    can_maintenance = (
        is_admin or
        can_view(user, 'menubar_pemeliharaan', cache=cache) or
        can_view(user, 'damage_report', cache=cache)
    )
    can_revenue = (
        is_admin or
        can_view(user, 'menubar_keuangan', cache=cache) or
        can_view(user, 'invoices', cache=cache)
    )
    can_attendance = (
        is_admin or
        (can_view(user, 'menubar_presensi', cache=cache) and can_view(user, 'attendance', cache=cache))
    )
    setting = AnalyticsSetting.get_settings()
    return render(request, 'analytics/diagram.html', {
        'can_edit': can_edit,
        'is_admin': can_edit,
        'can_occupancy': can_occupancy,
        'can_maintenance': can_maintenance,
        'can_revenue': can_revenue,
        'can_attendance': can_attendance,
        'setting': setting,
        'user_role': getattr(user, 'role', ''),
    })
