from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework import status
from django.shortcuts import render
from django.contrib.auth.decorators import login_required
from access.permissions import can_view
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
        can_revenue = can_view(user, 'invoices') if user else False
        data = calculate_analytics_summary(user_can_view_revenue=can_revenue)
        return Response(data)


class AnalyticsSettingsAPIView(APIView):
    """
    Pengaturan Diagram Analytics (Target okupansi, target pendapatan, rentang).
    Aturan B15: Semua role boleh membaca, HANYA Admin yang boleh mengubah (PUT).
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        setting = AnalyticsSetting.get_settings()
        return Response({
            'target_occupancy': setting.target_occupancy,
            'target_revenue': float(setting.target_revenue),
            'trend_range': setting.trend_range,
            'updated_at': setting.updated_at,
        })

    def put(self, request):
        # B15: Hanya Admin yang dapat menyimpan
        if not (request.user.is_superuser or request.user.role == 'Admin'):
            return Response(
                {'error': 'Akses Ditolak: Hanya Admin yang dapat mengubah pengaturan Diagram.'},
                status=status.HTTP_403_FORBIDDEN
            )

        setting = AnalyticsSetting.get_settings()
        target_occ = request.data.get('target_occupancy')
        target_rev = request.data.get('target_revenue')
        trend_range = request.data.get('trend_range')

        if target_occ is not None:
            setting.target_occupancy = int(target_occ)
        if target_rev is not None:
            setting.target_revenue = float(target_rev)
        if trend_range is not None:
            setting.trend_range = int(trend_range)

        try:
            setting.save()
            return Response({
                'message': 'Pengaturan Diagram berhasil disimpan.',
                'target_occupancy': setting.target_occupancy,
                'target_revenue': float(setting.target_revenue),
                'trend_range': setting.trend_range,
            })
        except Exception as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)


@login_required
def analytics_page_view(request):
    """
    Tampilan halaman Diagram Keseluruhan web.
    """
    is_admin = request.user.is_superuser or request.user.role == 'Admin'
    setting = AnalyticsSetting.get_settings()
    return render(request, 'analytics/diagram.html', {
        'is_admin': is_admin,
        'setting': setting,
    })
