from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework import status
from django.shortcuts import render
from django.http import HttpResponse
from .models import DisplayConfig, DashboardColumnConfig, ChangeStamp
from access.models import DisplayAccess


class DisplayLiveVersionAPIView(APIView):
    """
    Endpoint pembaruan data live Display (F-DP-4, Bab 21.1).
    Mengembalikan peta versi ChangeStamp seluruh komponen.
    Mendukung ETag / 304 Not Modified untuk menghemat bandwidth.
    """
    permission_classes = [AllowAny]

    def get(self, request):
        stamps = ChangeStamp.objects.all()
        versions = {stamp.component: stamp.version for stamp in stamps}
        
        # Buat ETag sederhana dari hash versi
        etag = f'"{hash(frozenset(versions.items()))}"'
        if_none_match = request.headers.get('If-None-Match')
        if if_none_match == etag:
            return HttpResponse(status=304)

        response = Response({'versions': versions})
        response['ETag'] = etag
        return response


class DisplayConfigAPIView(APIView):
    """
    Mengambil dan menyimpan konfigurasi slideshow Display (F-DP-1, F-DP-2, B16).
    """
    permission_classes = [AllowAny]

    def get(self, request):
        scope = request.query_params.get('scope', 'global')
        config = DisplayConfig.objects.filter(scope=scope).first()
        if not config:
            config, _ = DisplayConfig.objects.get_or_create(scope='global')
        return Response({
            'scope': config.scope,
            'slides': config.slides,
            'version': config.version,
            'updated_at': config.updated_at,
        })

    def put(self, request):
        if not request.user.is_authenticated:
            return Response({'error': 'Autentikasi diperlukan.'}, status=status.HTTP_401_UNAUTHORIZED)

        is_admin = request.user.is_superuser or request.user.role == 'Admin'
        user_role = request.user.role
        scope = request.data.get('scope', 'global')

        # Cek wewenang
        if not is_admin:
            access = DisplayAccess.objects.filter(role=user_role).first()
            if not (access and access.controls_own and scope == user_role):
                return Response({'error': 'Tidak memiliki hak mengubah konfigurasi Display ini.'}, status=status.HTTP_403_FORBIDDEN)

        config, _ = DisplayConfig.objects.get_or_create(scope=scope)
        slides = request.data.get('slides')
        if slides is not None:
            config.slides = slides

        try:
            config.save()
            ChangeStamp.bump('config')
            return Response({
                'message': 'Konfigurasi Display berhasil disimpan.',
                'scope': config.scope,
                'slides': config.slides,
                'version': config.version,
            })
        except Exception as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)


class DashboardColumnsAPIView(APIView):
    """
    Konfigurasi kolom tabel Dashboard (F-DK-2, B14).
    Minimal satu kolom harus aktif. Hanya Admin yang boleh mengubah.
    """
    permission_classes = [AllowAny]

    def get(self, request):
        col_config = DashboardColumnConfig.objects.first()
        if not col_config:
            col_config = DashboardColumnConfig.objects.create()
        return Response({
            'columns': col_config.columns,
            'version': col_config.version,
        })

    def put(self, request):
        if not (request.user.is_authenticated and (request.user.is_superuser or request.user.role == 'Admin')):
            return Response({'error': 'Hanya Admin yang dapat menyimpan konfigurasi kolom.'}, status=status.HTTP_403_FORBIDDEN)

        col_config = DashboardColumnConfig.objects.first()
        if not col_config:
            col_config = DashboardColumnConfig()

        columns = request.data.get('columns')
        if columns is not None:
            col_config.columns = columns

        try:
            col_config.save()
            ChangeStamp.bump('columns')
            return Response({
                'message': 'Konfigurasi kolom Dashboard berhasil disimpan.',
                'columns': col_config.columns,
                'version': col_config.version,
            })
        except Exception as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)


def display_fullscreen_view(request):
    """
    Halaman tayangan layar Display monitor (PRD Bab 6).
    """
    scope = request.GET.get('scope', 'global')
    config = DisplayConfig.objects.filter(scope=scope).first()
    if not config:
        config, _ = DisplayConfig.objects.get_or_create(scope='global')

    return render(request, 'display/fullscreen.html', {
        'scope': scope,
        'config': config,
    })
