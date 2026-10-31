from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework import status
from django.shortcuts import render
from django.contrib.auth.decorators import login_required
from django.views.decorators.csrf import ensure_csrf_cookie
from django.core.exceptions import ValidationError
from access.permissions import can_view, can_do
from .models import AnalyticsSetting
from .services import calculate_analytics_summary


class AnalyticsSummaryAPIView(APIView):
    """
    Endpoint ringkasan Diagram Keseluruhan (PRD Bab 5 & 21.2).
    Mengembalikan data agregasi server untuk Chart.js di web & Display.
    """
    permission_classes = [AllowAny]

    def get(self, request):
        user = request.user if request.user.is_authenticated else None
        can_revenue = (user.is_superuser or user.role == 'Admin' or can_view(user, 'invoices')) if user else False
        data = calculate_analytics_summary(user_can_view_revenue=can_revenue)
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
    """
    can_edit = (
        request.user.is_superuser or
        request.user.role == 'Admin' or
        can_do(request.user, 'tbl_analytics', 'edit') or
        can_do(request.user, 'analytics', 'edit')
    )
    can_revenue = (
        request.user.is_superuser or
        request.user.role == 'Admin' or
        can_view(request.user, 'invoices')
    )
    setting = AnalyticsSetting.get_settings()
    return render(request, 'analytics/diagram.html', {
        'can_edit': can_edit,
        'is_admin': can_edit,
        'can_revenue': can_revenue,
        'setting': setting,
    })
