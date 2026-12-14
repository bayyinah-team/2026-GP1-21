from rest_framework import serializers

from accounts.models import Organization


class WorkdaySettingsSerializer(serializers.ModelSerializer):
    workday_start = serializers.TimeField(format='%H:%M')
    workday_end = serializers.TimeField(format='%H:%M')
    grace_minutes = serializers.IntegerField(
        min_value=0, max_value=120,
        error_messages={
            'min_value': 'Grace period must be between 0 and 120 minutes.',
            'max_value': 'Grace period must be between 0 and 120 minutes.',
        },
    )

    class Meta:
        model = Organization
        fields = ['workday_start', 'workday_end', 'grace_minutes']

    def validate(self, attrs):
        start = attrs.get('workday_start', getattr(self.instance, 'workday_start', None))
        end = attrs.get('workday_end', getattr(self.instance, 'workday_end', None))
        if start is not None and end is not None and end <= start:
            raise serializers.ValidationError(
                {'workday_end': 'Workday end must be later than workday start.'},
            )
        return attrs


class CorrectionSerializer(serializers.Serializer):
    """HR correction: at least one of the two times. A time can be null to
    clear the check-out."""

    check_in_time = serializers.TimeField(required=False, allow_null=True)
    check_out_time = serializers.TimeField(required=False, allow_null=True)

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError(
                {'detail': 'Enter a check-in time, a check-out time, or both.'},
            )
        for field in ('check_in_time', 'check_out_time'):
            if attrs.get(field) is not None:
                attrs[field] = attrs[field].replace(microsecond=0)
        return attrs
