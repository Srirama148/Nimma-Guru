from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from materials.models import StudyMaterial

from .models import DocumentChunk


@receiver(post_save, sender=StudyMaterial)
def invalidate_material_index(sender, instance, **kwargs):
	DocumentChunk.objects.filter(study_material=instance).delete()


@receiver(post_delete, sender=StudyMaterial)
def delete_material_index(sender, instance, **kwargs):
	DocumentChunk.objects.filter(study_material=instance).delete()