from django.shortcuts import render, get_object_or_404, redirect
from django.db.models import Q, Count
from django.contrib.auth.models import User
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from datetime import date, timedelta
import json

# Django Rest Framework
from rest_framework import viewsets, filters
from rest_framework.permissions import IsAuthenticatedOrReadOnly
from django_filters.rest_framework import DjangoFilterBackend

# Spyne (SOAP) - CONFIGURACIÓN CORREGIDA PARA EVITAR EL ERROR DE IMPORTACIÓN
from django.views.decorators.csrf import csrf_exempt
from spyne.application import Application
from spyne.decorator import rpc
from spyne.service import ServiceBase
from spyne.model.primitive import Unicode, Integer
from spyne.model.complex import ComplexModel, Array
from spyne.server.django import DjangoApplication
from spyne.protocol.soap import Soap11 # Usamos Soap11 directamente

from .models import Libro, Autor, Categoria, Editorial, Prestamo
from .serializers import (
    LibroSerializer, AutorSerializer, CategoriaSerializer,
    EditorialSerializer, PrestamoSerializer
)

# ========== API REST VIEWSETS ==========

class LibroViewSet(viewsets.ModelViewSet):
    queryset = Libro.objects.all()
    serializer_class = LibroSerializer
    permission_classes = [IsAuthenticatedOrReadOnly]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['categoria', 'autor', 'editorial', 'estado']
    search_fields = ['titulo', 'isbn', 'autor__nombre', 'autor__apellido']
    ordering_fields = ['titulo', 'fecha_publicacion', 'stock_disponible']
    ordering = ['titulo']

class AutorViewSet(viewsets.ModelViewSet):
    queryset = Autor.objects.all()
    serializer_class = AutorSerializer
    permission_classes = [IsAuthenticatedOrReadOnly]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ['nombre', 'apellido', 'nacionalidad']
    ordering_fields = ['nombre', 'apellido']
    ordering = ['apellido']

class CategoriaViewSet(viewsets.ModelViewSet):
    queryset = Categoria.objects.all()
    serializer_class = CategoriaSerializer
    permission_classes = [IsAuthenticatedOrReadOnly]

class EditorialViewSet(viewsets.ModelViewSet):
    queryset = Editorial.objects.all()
    serializer_class = EditorialSerializer
    permission_classes = [IsAuthenticatedOrReadOnly]

class PrestamoViewSet(viewsets.ModelViewSet):
    queryset = Prestamo.objects.all()
    serializer_class = PrestamoSerializer
    permission_classes = [IsAuthenticatedOrReadOnly]
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['estado', 'usuario', 'libro']
    ordering_fields = ['fecha_prestamo', 'fecha_devolucion_esperada']
    ordering = ['-fecha_prestamo']

# ========== SERVICIO SOAP ==========

class LibroModelSoap(ComplexModel):
    id = Integer
    titulo = Unicode
    isbn = Unicode
    estado = Unicode

class SoapService(ServiceBase):
    @rpc(Integer, _returns=LibroModelSoap)
    def obtener_libro(ctx, libro_id):
        try:
            libro = Libro.objects.get(pk=libro_id)
            return LibroModelSoap(id=libro.id, titulo=libro.titulo, isbn=libro.isbn, estado=libro.estado)
        except Libro.DoesNotExist:
            return None

    @rpc(_returns=Array(LibroModelSoap))
    def listar_libros(ctx):
        libros = Libro.objects.all()
        return [LibroModelSoap(id=l.id, titulo=l.titulo, isbn=l.isbn, estado=l.estado) for l in libros]

    @rpc(Integer, Integer, Integer, _returns=Unicode)
    def crear_prestamo(ctx, libro_id, usuario_id, dias_prestamo):
        try:
            libro = Libro.objects.get(pk=libro_id)
            usuario = User.objects.get(pk=usuario_id)
            if libro.stock_disponible <= 0:
                return "Error: No hay stock disponible"
            
            f_dev = date.today() + timedelta(days=dias_prestamo)
            Prestamo.objects.create(libro=libro, usuario=usuario, fecha_devolucion_esperada=f_dev, estado='activo')
            libro.stock_disponible -= 1
            libro.save()
            return "Préstamo creado con éxito vía SOAP"
        except Exception as e:
            return f"Error: {str(e)}"

# Cambiamos SoapDict por Soap11 para evitar el error de modulo no encontrado
soap_app = Application(
    [SoapService], 
    tns='biblioteca.soap.services',
    in_protocol=Soap11(validator='soft'), 
    out_protocol=Soap11()
)

django_soap_app = csrf_exempt(DjangoApplication(soap_app))

# ========== VISTAS TRADICIONALES (HTML) ==========

def index(request):
    context = {
        'total_libros': Libro.objects.count(),
        'total_autores': Autor.objects.count(),
        'prestamos_activos': Prestamo.objects.filter(estado='activo').count(),
        'total_usuarios': User.objects.count(),
    }
    return render(request, 'libros/index.html', context)

def catalogo(request):
    libros_list = Libro.objects.select_related('autor', 'categoria', 'editorial').all()
    
    categoria_id = request.GET.get('categoria')
    autor_id = request.GET.get('autor')
    estado = request.GET.get('estado')
    
    if categoria_id:
        libros_list = libros_list.filter(categoria_id=categoria_id)
    if autor_id:
        libros_list = libros_list.filter(autor_id=autor_id)
    if estado == 'disponible':
        libros_list = libros_list.filter(stock_disponible__gt=0)
    elif estado == 'prestado':
        libros_list = libros_list.filter(stock_disponible=0)
    
    paginator = Paginator(libros_list, 12)
    page_number = request.GET.get('page')
    libros = paginator.get_page(page_number)
    
    context = {
        'libros': libros,
        'total_libros': Libro.objects.count(),
        'categorias': Categoria.objects.all(),
        'autores': Autor.objects.all(),
    }
    return render(request, 'libros/catalogo.html', context)

def detalle_libro(request, libro_id):
    libro = get_object_or_404(Libro.objects.select_related('autor', 'categoria', 'editorial'), id=libro_id)
    return render(request, 'libros/detalle_libro.html', {'libro': libro})

def busqueda(request):
    query = request.GET.get('q', '')
    resultados = []
    if query:
        resultados = Libro.objects.filter(
            Q(titulo__icontains=query) | Q(isbn__icontains=query) |
            Q(autor__nombre__icontains=query) | Q(autor__apellido__icontains=query)
        ).select_related('autor', 'categoria')[:50]
    
    context = {'query': query, 'resultados': resultados}
    return render(request, 'libros/busqueda.html', context)

def estadisticas(request):
    libros_por_categoria = Categoria.objects.annotate(total=Count('libro')).order_by('-total')
    categorias_labels = list(libros_por_categoria.values_list('nombre', flat=True))
    categorias_data = list(libros_por_categoria.values_list('total', flat=True))
    
    context = {
        'total_libros': Libro.objects.count(),
        'categorias_labels': json.dumps(categorias_labels),
        'categorias_data': json.dumps(categorias_data),
        'prestamos_activos': Prestamo.objects.filter(estado='activo').count(),
    }
    return render(request, 'libros/estadisticas.html', context)

@login_required
def mi_cuenta(request):
    prestamos_activos = Prestamo.objects.filter(usuario=request.user, estado='activo').select_related('libro', 'libro__autor')
    return render(request, 'libros/mi_cuenta.html', {'prestamos_activos': prestamos_activos})

@login_required
def solicitar_prestamo(request, libro_id):
    libro = get_object_or_404(Libro, id=libro_id)
    if request.method == 'POST' and libro.stock_disponible > 0:
        dias = int(request.POST.get('dias', 14))
        Prestamo.objects.create(
            libro=libro, usuario=request.user, 
            fecha_devolucion_esperada=date.today() + timedelta(days=dias),
            estado='activo'
        )
        libro.stock_disponible -= 1
        libro.save()
        return redirect('mi_cuenta')
    return render(request, 'libros/solicitar_prestamo.html', {'libro': libro})

@login_required
def renovar_prestamo(request, prestamo_id):
    prestamo = get_object_or_404(Prestamo, id=prestamo_id, usuario=request.user)
    if prestamo.estado == 'activo':
        prestamo.fecha_devolucion_esperada += timedelta(days=14)
        prestamo.estado = 'renovado'
        prestamo.save()
    return redirect('mi_cuenta')