#include "SPSettings.h"
#include "Components/WidgetSwitcher.h"
#include "Components/Image.h"
#include "Components/ScaleBox.h"
#include "Components/Overlay.h"
#include "Components/OverlaySlot.h"
#include "K2Node_CallFunction.h"
#include "K2Node_VariableGet.h"
#include "AssetRegistry/AssetRegistryModule.h"
#include "Blueprint/UserWidget.h"
#include "Blueprint/WidgetBlueprintGeneratedClass.h"
#include "Blueprint/WidgetTree.h"
#include "Brushes/SlateRoundedBoxBrush.h"
#include "Components/Border.h"
#include "Components/Button.h"
#include "Components/ButtonSlot.h"
#include "Components/CanvasPanel.h"
#include "Components/CanvasPanelSlot.h"
#include "Components/CheckBox.h"
#include "Components/HorizontalBox.h"
#include "Components/HorizontalBoxSlot.h"
#include "Components/ScrollBox.h"
#include "Components/SizeBox.h"
#include "Components/Slider.h"
#include "Components/TextBlock.h"
#include "Components/VerticalBox.h"
#include "Components/VerticalBoxSlot.h"
#include "Kismet/KismetMathLibrary.h"
#include "EdGraph/EdGraph.h"
#include "EdGraph/EdGraphPin.h"
#include "EdGraphSchema_K2.h"
#include "EdGraphSchema_K2_Actions.h"
#include "HAL/FileManager.h"
#include "K2Node_ComponentBoundEvent.h"
#include "K2Node_VariableSet.h"
#include "Kismet2/BlueprintEditorUtils.h"
#include "Kismet2/KismetEditorUtilities.h"
#include "Misc/PackageName.h"
#include "Misc/Paths.h"
#include "UObject/Package.h"
#include "UObject/SavePackage.h"
#include "UObject/UnrealType.h"
#include "WidgetBlueprint.h"

void SPAddPanelLogic(UWidgetBlueprint* Blueprint);
void SPAddMotionLogic(UWidgetBlueprint* Blueprint);

namespace
{

const FName CloseButtonName(TEXT("ClosePanel"));
const FName CloseRequestName(TEXT("bCloseRequested"));

const FLinearColor Ivory = FLinearColor::FromSRGBColor(FColor(248, 244, 233));
const FLinearColor Muted = FLinearColor::FromSRGBColor(FColor(163, 184, 202));
const FLinearColor Mint = FLinearColor::FromSRGBColor(FColor(142, 228, 219));
const FLinearColor Frame = FLinearColor::FromSRGBColor(FColor(61, 81, 102));
const FLinearColor PanelFill = FLinearColor::FromSRGBColor(FColor(18, 24, 37, 248));
const FLinearColor ControlFill = FLinearColor::Transparent;
const FLinearColor ControlEdge = FLinearColor(0.69f,0.85f,0.91f,0.33f);
const FLinearColor ControlHover = FLinearColor(0.20f,0.69f,0.68f,0.16f);
const FLinearColor ControlPressed = FLinearColor(0.03f,0.12f,0.16f,0.40f);

UTextBlock* MakeText(UWidgetTree& Tree, FName Name, const TCHAR* Text, float Size,
    const FLinearColor& Color, FName Typeface, int32 LetterSpacing = 0)
{
    UTextBlock* Label = Tree.ConstructWidget<UTextBlock>(UTextBlock::StaticClass(), Name);
    FSlateFontInfo Font = Label->GetFont();
    Font.Size = Size;
    Font.TypefaceFontName = Typeface;
    Font.LetterSpacing = LetterSpacing;
    if(!SPSettings().Background.IsEmpty()){
        Font.OutlineSettings.OutlineSize=1;
        Font.OutlineSettings.OutlineColor=FLinearColor(0.004f,0.008f,0.016f,0.92f);
        Label->SetShadowColorAndOpacity(FLinearColor(0,0,0,0.60f));
        Label->SetShadowOffset(FVector2D(0,1));
    }
    Label->SetFont(Font);
    Label->SetText(FText::AsCultureInvariant(FString(Text)));
    const auto Ink=SPSettings().Background.IsEmpty()?Color:FMath::Lerp(Color,FLinearColor::White,0.21f);
    Label->SetColorAndOpacity(FSlateColor(Ink));
    Label->SetVisibility(ESlateVisibility::HitTestInvisible);
    return Label;
}

UButton* MakeButton(UWidgetTree& Tree, FName Name, const FLinearColor& Normal)
{
    UButton* Button = Tree.ConstructWidget<UButton>(UButton::StaticClass(), Name);
    FButtonStyle Style;
    Style.SetNormal(FSlateRoundedBoxBrush(Normal, 7.0f, ControlEdge, 1.0f));
    Style.SetHovered(FSlateRoundedBoxBrush(ControlHover, 7.0f, Mint, 1.0f));
    Style.SetPressed(FSlateRoundedBoxBrush(ControlPressed, 7.0f, Frame, 1.0f));
    Style.SetDisabled(FSlateRoundedBoxBrush(Normal, 7.0f, ControlEdge, 1.0f));
    Style.SetNormalPadding(FMargin(0.0f));
    Style.SetPressedPadding(FMargin(0.0f));
    Button->SetStyle(Style);
    Button->bIsVariable = true;

    // UButton has no public focusability setter in UE 5.4.
    PRAGMA_DISABLE_DEPRECATION_WARNINGS
    Button->IsFocusable = false;
    PRAGMA_ENABLE_DEPRECATION_WARNINGS
    return Button;
}

void PlaceAtRight(UCanvasPanel& Root, UWidget& Widget, FVector2D Offset, float VerticalAlignment)
{
    UCanvasPanelSlot* Slot = Root.AddChildToCanvas(&Widget);
    Slot->SetAnchors(FAnchors(1.0f, 0.5f));
    Slot->SetAlignment(FVector2D(1.0f, VerticalAlignment));
    Slot->SetPosition(Offset);
    Slot->SetAutoSize(true);
}

void BuildWidgetTree(UWidgetTree& Tree)
{
    const FName Bold(TEXT("Bold"));
    const FName Regular(TEXT("Regular"));

    UCanvasPanel* Root = Tree.ConstructWidget<UCanvasPanel>(UCanvasPanel::StaticClass(), TEXT("CloakViewport"));
    Tree.RootWidget = Root;
    Root->SetVisibility(ESlateVisibility::SelfHitTestInvisible);

    UBorder* Panel = Tree.ConstructWidget<UBorder>(UBorder::StaticClass(), TEXT("CloakPanel"));
    Panel->SetBrush(FSlateRoundedBoxBrush(PanelFill, 12.0f, Frame, 1.0f));
    Panel->SetPadding(FMargin(14.0f));
    Panel->SetVisibility(ESlateVisibility::Collapsed);
    Panel->bIsVariable = true;
    PlaceAtRight(*Root, *Panel, FVector2D(-36.0, 0.0), 0.5f);

    USizeBox* PanelWidth = Tree.ConstructWidget<USizeBox>(USizeBox::StaticClass(), TEXT("CloakPanelWidth"));
    PanelWidth->SetWidthOverride(458.0f);
    if(SPSettings().Background.IsEmpty()){
        Panel->SetContent(PanelWidth);
    }else{
        // Only the foreground determines desired size. Scale/crop after Slate
        // assigns the final panel rectangle, including when the viewport changes.
        Panel->SetPadding(FMargin(1.f));
        auto* Layers=Tree.ConstructWidget<UOverlay>(UOverlay::StaticClass(),TEXT("SPPanelLayers"));
        Panel->SetContent(Layers);
        auto* Back=Tree.ConstructWidget<USizeBox>(USizeBox::StaticClass(),TEXT("SPArtArea"));
        Back->SetWidthOverride(0.f);Back->SetHeightOverride(0.f);
        Back->SetVisibility(ESlateVisibility::HitTestInvisible);
        Back->SetClipping(EWidgetClipping::ClipToBounds);
        auto* BackSlot=Layers->AddChildToOverlay(Back);
        BackSlot->SetHorizontalAlignment(HAlign_Fill);BackSlot->SetVerticalAlignment(VAlign_Fill);
        auto* Fit=Tree.ConstructWidget<UScaleBox>(UScaleBox::StaticClass(),TEXT("SPArtFit"));
        Fit->SetStretch(EStretch::ScaleToFill);Back->SetContent(Fit);
        auto* Art=Tree.ConstructWidget<UImage>(UImage::StaticClass(),TEXT("SPPanelBackground"));
        Art->bIsVariable=true;
        Art->SetVisibility(ESlateVisibility::Collapsed);
        Art->SetOpacity(SPSettings().ImageOpacity);
        Fit->SetContent(Art);
        auto* Front=Layers->AddChildToOverlay(PanelWidth);
        Front->SetHorizontalAlignment(HAlign_Fill);Front->SetVerticalAlignment(VAlign_Fill);
        Front->SetPadding(FMargin(13.f));
    }
    UVerticalBox* Layout = Tree.ConstructWidget<UVerticalBox>(UVerticalBox::StaticClass(), TEXT("CloakPanelLayout"));
    PanelWidth->SetContent(Layout);

    UButton* Handle = MakeButton(Tree, TEXT("SPDragBar"), ControlFill);
    USizeBox* GripSize=Tree.ConstructWidget<USizeBox>(USizeBox::StaticClass(),TEXT("GripSize"));
    GripSize->SetHeightOverride(20.f);
    GripSize->SetContent(Handle);
    Handle->SetContent(MakeText(Tree,TEXT("GripMark"),TEXT("  -  -  -  -  -  "),10.f,Muted,Bold,130));
    Layout->AddChildToVerticalBox(GripSize)->SetPadding(FMargin(0,0,0,9));
    UHorizontalBox* Header = Tree.ConstructWidget<UHorizontalBox>(UHorizontalBox::StaticClass(), TEXT("CloakHeader"));
    Layout->AddChildToVerticalBox(Header);
    UHorizontalBoxSlot* TitleSlot = Header->AddChildToHorizontalBox(
        MakeText(Tree, TEXT("CharacterTitle"), *SPSettings().Character.ToUpper(), 16.0f, Mint, Bold, 125));
    TitleSlot->SetSize(FSlateChildSize(ESlateSizeRule::Fill));
    TitleSlot->SetVerticalAlignment(VAlign_Center);

    USizeBox* CloseSize = Tree.ConstructWidget<USizeBox>(USizeBox::StaticClass(), TEXT("CloseButtonSize"));
    CloseSize->SetWidthOverride(30.0f);
    CloseSize->SetHeightOverride(29.0f);
    Header->AddChildToHorizontalBox(CloseSize);
    UButton* CloseButton = MakeButton(Tree, CloseButtonName, ControlFill);
    CloseSize->SetContent(CloseButton);
    UButtonSlot* CloseSlot = CastChecked<UButtonSlot>(CloseButton->SetContent(
        MakeText(Tree, TEXT("CloseLabel"), TEXT("X"), 12.0f, Ivory, Bold)));
    CloseSlot->SetPadding(FMargin(0.0f));
    CloseSlot->SetHorizontalAlignment(HAlign_Center);
    CloseSlot->SetVerticalAlignment(VAlign_Center);

    const auto& Config=SPSettings();
    const auto& Controls=Config.Controls;
    const int32 Count=Config.Pages();
    UWidgetSwitcher* Deck=nullptr;
    if(Count>1){
        Deck=Tree.ConstructWidget<UWidgetSwitcher>(UWidgetSwitcher::StaticClass(),TEXT("SPPages"));
        Deck->bIsVariable=true;
        Layout->AddChildToVerticalBox(Deck);
    }
    UVerticalBox* List=nullptr;
    UHorizontalBox* Row=nullptr;
    for(int32 I=0;I<Controls.Num();++I){
        const auto& C=Controls[I];
        if(I%FSPSettings::PerPage==0){
            const int32 P=I/FSPSettings::PerPage;
            List=Tree.ConstructWidget<UVerticalBox>(UVerticalBox::StaticClass(),FName(*FString::Printf(TEXT("SPList_%d"),P)));
            if(Deck){
                auto* Page=Tree.ConstructWidget<UVerticalBox>(UVerticalBox::StaticClass(),FName(*FString::Printf(TEXT("SPPage_%d"),P)));
                Deck->AddChild(Page);
                auto* Grid=Tree.ConstructWidget<USizeBox>(USizeBox::StaticClass(),FName(*FString::Printf(TEXT("SPGrid_%d"),P)));
                Grid->SetHeightOverride(330.f);
                Grid->SetContent(List); Page->AddChildToVerticalBox(Grid);
                auto* Nav=Tree.ConstructWidget<UHorizontalBox>(UHorizontalBox::StaticClass(),FName(*FString::Printf(TEXT("SPNav_%d"),P)));
                Page->AddChildToVerticalBox(Nav)->SetPadding(FMargin(0,11,0,0));
                auto Arrow=[&](bool Next){
                    const FName Key=Config.PageKey(Next,P);
                    auto* Btn=MakeButton(Tree,Key,ControlFill);
                    const FName Label(*(Key.ToString()+TEXT("_Label")));
                    Btn->SetContent(MakeText(Tree,Label,Next?TEXT("NEXT   >"):TEXT("<   PREV"),11.f,Ivory,Bold,65));
                    auto* Box=Tree.ConstructWidget<USizeBox>(USizeBox::StaticClass(),FName(*(Key.ToString()+TEXT("_Size"))));
                    Box->SetWidthOverride(112.f);Box->SetHeightOverride(28.f);Box->SetContent(Btn);
                    Nav->AddChildToHorizontalBox(Box);
                };
                Arrow(false);
                auto* Counter=MakeText(Tree,FName(*FString::Printf(TEXT("SPPageCount_%d"),P)),*FString::Printf(TEXT("%02d   /   %02d"),P+1,Count),12.f,Mint,Bold,90);
                auto* Middle=Nav->AddChildToHorizontalBox(Counter);
                Middle->SetSize(FSlateChildSize(ESlateSizeRule::Fill));
                Middle->SetHorizontalAlignment(HAlign_Center);Middle->SetVerticalAlignment(VAlign_Center);
                Arrow(true);
            }else Layout->AddChildToVerticalBox(List);
        }
        const auto Name=[I](const TCHAR* Base){return FName(*FString::Printf(TEXT("%s_%d"),Base,I));};
        if(I%2==0){Row=Tree.ConstructWidget<UHorizontalBox>(UHorizontalBox::StaticClass(),Name(TEXT("Group")));List->AddChild(Row);}
        USizeBox* Box=Tree.ConstructWidget<USizeBox>(USizeBox::StaticClass(),Name(TEXT("Card")));
        Box->SetHeightOverride(56.f);
        UHorizontalBoxSlot* Card=Row->AddChildToHorizontalBox(Box);
        Card->SetPadding(FMargin(I%2?5.f:0.f,10.f,I%2?0.f:5.f,0.f));
        Card->SetSize(FSlateChildSize(ESlateSizeRule::Fill));
        UButton* Btn=MakeButton(Tree,C.Button,ControlFill); Box->SetContent(Btn);
        auto* Line=Tree.ConstructWidget<UHorizontalBox>(UHorizontalBox::StaticClass(),Name(TEXT("Line")));
        auto* Content=CastChecked<UButtonSlot>(Btn->SetContent(Line));Content->SetHorizontalAlignment(HAlign_Fill);
        Content->SetVerticalAlignment(VAlign_Center);Content->SetPadding(FMargin(12,5));
        auto* Stack=Tree.ConstructWidget<UVerticalBox>(UVerticalBox::StaticClass(),Name(TEXT("Stack")));
        Line->AddChildToHorizontalBox(Stack)->SetSize(FSlateChildSize(ESlateSizeRule::Fill));
        auto* Caption=MakeText(Tree,Name(TEXT("Title")),*C.Title,14.f,Ivory,Bold);
        if(C.Outfit())Caption->bIsVariable=true;
        Caption->SetTextOverflowPolicy(ETextOverflowPolicy::Ellipsis);
        Stack->AddChildToVerticalBox(Caption);
        Stack->AddChildToVerticalBox(MakeText(Tree,Name(TEXT("Shortcut")),*C.Key,10.f,Muted,Bold,55))->SetPadding(FMargin(0,2,0,0));
        auto* Badge=Tree.ConstructWidget<UBorder>(UBorder::StaticClass(),Name(TEXT("Badge")));
        Badge->SetBrush(FSlateRoundedBoxBrush(FLinearColor::Transparent,6.f,ControlEdge,1.f));Badge->SetPadding(FMargin(8,4));
        Badge->SetVisibility(ESlateVisibility::HitTestInvisible);
        auto* StatusLabel=MakeText(Tree,C.Status,C.Indexed()?*C.Badge(0):TEXT("ON"),11.f,C.Indexed()?FLinearColor::FromSRGBColor(FColor(255,202,137)):Mint,Bold,45);StatusLabel->bIsVariable=true;
        Badge->SetContent(StatusLabel);Line->AddChildToHorizontalBox(Badge)->SetVerticalAlignment(VAlign_Center);
        if(I==Controls.Num()-1 && I%2==0 && Count>1){
            auto* Blank=Tree.ConstructWidget<USizeBox>(USizeBox::StaticClass(),TEXT("SPEmptyCell"));
            auto* Slot=Row->AddChildToHorizontalBox(Blank);
            Slot->SetSize(FSlateChildSize(ESlateSizeRule::Fill));Slot->SetPadding(FMargin(5,10,0,0));
        }
    }
    UVerticalBox* MorphList=Layout;
    if(Config.MorphControls.Num()>5){
        auto* Limit=Tree.ConstructWidget<USizeBox>(USizeBox::StaticClass(),TEXT("SPShapeBounds"));
        Limit->SetHeightOverride(Count>0?134.f:260.f);
        Layout->AddChildToVerticalBox(Limit);
        auto* Scroll=Tree.ConstructWidget<UScrollBox>(UScrollBox::StaticClass(),TEXT("SPShapeScroll"));
        Limit->SetContent(Scroll);
        MorphList=Tree.ConstructWidget<UVerticalBox>(UVerticalBox::StaticClass(),TEXT("SPShapeList"));
        Scroll->AddChild(MorphList);
    }
    for(int32 I=0;I<Config.MorphControls.Num();++I){
        const auto& M=Config.MorphControls[I];
        auto* MorphRow=Tree.ConstructWidget<UHorizontalBox>(UHorizontalBox::StaticClass(),FName(*FString::Printf(TEXT("SPMorphRow_%d"),I)));
        MorphList->AddChildToVerticalBox(MorphRow)->SetPadding(FMargin(0,7,0,0));
        auto* Label=MakeText(Tree,M.LabelWidget,*M.Label,12.f,Ivory,Bold);Label->bIsVariable=true;
        Label->SetTextOverflowPolicy(ETextOverflowPolicy::Ellipsis);
        MorphRow->AddChildToHorizontalBox(Label)->SetSize(FSlateChildSize(ESlateSizeRule::Fill));
        auto* Status=MakeText(Tree,M.Status,M.Mode==TEXT("FOLLOW")?TEXT("LINK"):TEXT("0"),10.f,Mint,Bold,45);Status->bIsVariable=true;
        // A longer numeric label must not move the thumb underneath the pointer.
        auto* StatusBox=Tree.ConstructWidget<USizeBox>(USizeBox::StaticClass(),FName(*FString::Printf(TEXT("SPMorphReadout_%d"),I)));
        StatusBox->SetWidthOverride(42.f);
        StatusBox->SetContent(Status);
        MorphRow->AddChildToHorizontalBox(StatusBox)->SetPadding(FMargin(8,0,0,0));
        if(M.Mode==TEXT("FOLLOW")){
            continue;
        }
        auto* Slider=Tree.ConstructWidget<USlider>(USlider::StaticClass(),M.SliderWidget);
        Slider->bIsVariable=true;Slider->SetMinValue(0.f);Slider->SetMaxValue(1.f);
        Slider->SetStepSize(0.005f);Slider->SetValue(M.Mode==TEXT("ANIMATED")?FMath::Clamp((M.Speed-.1f)/1.9f,0.f,1.f):M.Default);
        // The same capture path as the panel grip. The slider only paints the value.
        Slider->SetVisibility(ESlateVisibility::HitTestInvisible);
        Slider->SetIndentHandle(false);
        auto* Track=MakeButton(Tree,M.Track(),FLinearColor::Transparent);
        auto* TrackContent=CastChecked<UButtonSlot>(Track->SetContent(Slider));
        TrackContent->SetHorizontalAlignment(HAlign_Fill);
        TrackContent->SetVerticalAlignment(VAlign_Center);
        TrackContent->SetPadding(FMargin(0.f,4.f));
        MorphRow->AddChildToHorizontalBox(Track)->SetSize(FSlateChildSize(ESlateSizeRule::Fill));
        if(M.Mode==TEXT("ANIMATED")){
            auto* Play=Tree.ConstructWidget<UCheckBox>(UCheckBox::StaticClass(),M.PlayButton);
            Play->bIsVariable=true;Play->SetIsChecked(M.Playing);
            auto* PlayCaption=MakeText(Tree,FName(*FString::Printf(TEXT("SPMorphPlayLabel_%d"),I)),M.Playing?TEXT("PAUSE"):TEXT("PLAY"),10.f,Mint,Bold,45);
            PlayCaption->bIsVariable=true;
            Play->SetContent(PlayCaption);
            MorphRow->AddChildToHorizontalBox(Play)->SetPadding(FMargin(8,0,0,0));
        }
    }
    auto* Stats=MakeText(Tree,TEXT("SPMetrics"),TEXT(""),11.f,Mint,Regular,45);
    Stats->bIsVariable=true;
    Layout->AddChildToVerticalBox(Stats)->SetPadding(FMargin(2,11,0,0));
    const FString Footer=FString::Printf(TEXT("%02d   CONTROLS                                   %s    CLOSE"),Controls.Num()+Config.MorphControls.Num(),*SPSettings().PanelKey);
    Layout->AddChildToVerticalBox(MakeText(Tree,TEXT("PanelFooter"),*Footer,10.f,Muted,Regular,70))->SetPadding(FMargin(2,13,0,0));

}

bool AddClickRequest(UWidgetBlueprint& Blueprint, UEdGraph& Graph, FName ButtonName, FName RequestName, float Y, FName Signal=TEXT("OnClicked"), bool ValueOn=true, FName Sample=NAME_None)
{
    const FObjectProperty* Button = FindFProperty<FObjectProperty>(Blueprint.SkeletonGeneratedClass, ButtonName);
    const FMulticastDelegateProperty* Clicked = FindFProperty<FMulticastDelegateProperty>(
        UButton::StaticClass(), Signal);
    if (!Button || !Clicked)
    {
        return false;
    }

    UK2Node_ComponentBoundEvent* Event = FEdGraphSchemaAction_K2NewNode::SpawnNode<UK2Node_ComponentBoundEvent>(
        &Graph, FVector2D(-760.0, Y), EK2NewNodeFlags::None,
        [Button, Clicked](UK2Node_ComponentBoundEvent* Node)
        {
            Node->InitializeComponentBoundEventParams(Button, Clicked);
        });
    const UEdGraphSchema_K2* Schema = CastChecked<UEdGraphSchema_K2>(Graph.GetSchema());
    UK2Node_VariableSet* SetRequest = Schema->SpawnVariableSetNode(FVector2D(-402.0, Y), &Graph, RequestName, nullptr);
    if (!Event || !SetRequest)
    {
        return false;
    }

    UEdGraphPin* Value = SetRequest->FindPin(RequestName, EGPD_Input);
    UEdGraphPin* Then = Event->FindPin(UEdGraphSchema_K2::PN_Then, EGPD_Output);
    UEdGraphPin* Execute = SetRequest->FindPin(UEdGraphSchema_K2::PN_Execute, EGPD_Input);
    if (!Value || !Then || !Execute || !Schema->TryCreateConnection(Then, Execute))
    {
        return false;
    }
    Schema->TrySetDefaultValue(*Value, ValueOn?TEXT("true"):TEXT("false"));
    if(!Sample.IsNone()){
        // Sample on press too, so a click between two frames is not lost.
        auto* Read=FEdGraphSchemaAction_K2NewNode::SpawnNode<UK2Node_CallFunction>(
            &Graph,FVector2D(-80,Y),EK2NewNodeFlags::None,
            [&](auto* N){N->FunctionReference.SetSelfMember(Sample);});
        if(!Read || !Schema->TryCreateConnection(SetRequest->GetThenPin(),Read->FindPinChecked(UEdGraphSchema_K2::PN_Execute)))return false;
    }
    return Value->DefaultValue == (ValueOn?TEXT("true"):TEXT("false"));
}

bool AddMorphPlayEvent(UWidgetBlueprint& Blueprint,UEdGraph& Graph,const FSPMorphControl& M,float Y){
    const auto* Field=FindFProperty<FObjectProperty>(Blueprint.SkeletonGeneratedClass,M.PlayButton);
    const auto* Signal=FindFProperty<FMulticastDelegateProperty>(UCheckBox::StaticClass(),TEXT("OnCheckStateChanged"));
    if(!Field||!Signal)return false;
    auto* Event=FEdGraphSchemaAction_K2NewNode::SpawnNode<UK2Node_ComponentBoundEvent>(&Graph,FVector2D(-760,Y),
        EK2NewNodeFlags::None,[&](auto* N){N->InitializeComponentBoundEventParams(Field,Signal);});
    if(!Event)return false;
    const auto* Schema=CastChecked<UEdGraphSchema_K2>(Graph.GetSchema());
    auto* SetValue=Schema->SpawnVariableSetNode(FVector2D(-450,Y),&Graph,M.PlayingState,nullptr);
    auto* Dirty=Schema->SpawnVariableSetNode(FVector2D(-220,Y),&Graph,TEXT("SPRefresh"),nullptr);
    auto* Changed=Schema->SpawnVariableSetNode(FVector2D(0,Y),&Graph,TEXT("bSPChanged"),nullptr);
    auto* Value=Event->FindPin(TEXT("bIsChecked"),EGPD_Output);
    if(!SetValue||!Dirty||!Changed||!Value)return false;
    if(!Schema->TryCreateConnection(Value,SetValue->FindPin(M.PlayingState,EGPD_Input))||
       !Schema->TryCreateConnection(Event->FindPinChecked(UEdGraphSchema_K2::PN_Then,EGPD_Output),SetValue->FindPinChecked(UEdGraphSchema_K2::PN_Execute))||
       !Schema->TryCreateConnection(SetValue->GetThenPin(),Dirty->FindPinChecked(UEdGraphSchema_K2::PN_Execute))||
       !Schema->TryCreateConnection(Dirty->GetThenPin(),Changed->FindPinChecked(UEdGraphSchema_K2::PN_Execute)))return false;
    Schema->TrySetDefaultValue(*Dirty->FindPinChecked(TEXT("SPRefresh")),TEXT("true"));
    Schema->TrySetDefaultValue(*Changed->FindPinChecked(TEXT("bSPChanged")),TEXT("true"));
    return true;
}

bool AddPageChange(UWidgetBlueprint& BP,UEdGraph& Graph,FName Name,int32 Index,int32 Y)
{
    const auto* Field=FindFProperty<FObjectProperty>(BP.SkeletonGeneratedClass,Name);
    const auto* Signal=FindFProperty<FMulticastDelegateProperty>(UButton::StaticClass(),TEXT("OnClicked"));
    if(!Field || !Signal)return false;
    auto* Event=FEdGraphSchemaAction_K2NewNode::SpawnNode<UK2Node_ComponentBoundEvent>(&Graph,FVector2D(-760,Y),
        EK2NewNodeFlags::None,[&](auto* N){ N->InitializeComponentBoundEventParams(Field,Signal); });
    const auto* Schema=GetDefault<UEdGraphSchema_K2>();
    auto* Deck=Schema->SpawnVariableGetNode(FVector2D(-550,Y+100),&Graph,TEXT("SPPages"),nullptr);
    auto* Change=FEdGraphSchemaAction_K2NewNode::SpawnNode<UK2Node_CallFunction>(&Graph,FVector2D(-290,Y),
        EK2NewNodeFlags::None,[](auto* N){ N->SetFromFunction(UWidgetSwitcher::StaticClass()->FindFunctionByName(TEXT("SetActiveWidgetIndex"))); });
    if(!Event || !Deck || !Change)return false;
    Schema->TrySetDefaultValue(*Change->FindPinChecked(TEXT("Index")),FString::FromInt(Index));
    return Schema->TryCreateConnection(Event->FindPinChecked(UEdGraphSchema_K2::PN_Then),Change->GetExecPin()) &&
           Schema->TryCreateConnection(Deck->FindPinChecked(TEXT("SPPages"),EGPD_Output),Change->FindPinChecked(UEdGraphSchema_K2::PN_Self));
}

bool CompilePanel(UWidgetBlueprint& Blueprint)
{
    FBlueprintEditorUtils::MarkBlueprintAsStructurallyModified(&Blueprint);
    FKismetEditorUtilities::CompileBlueprint(&Blueprint, EBlueprintCompileOptions::SkipGarbageCollection);
    return Blueprint.Status != BS_Error && Blueprint.GeneratedClass && Blueprint.SkeletonGeneratedClass;
}
}

UClass* SPBuildPanel()
{
    const bool Silent=!SPSettings().HasPanel();
    const FName PanelAssetName(*FPackageName::GetShortName(SPSettings().Widget));
    const TCHAR* PanelPackagePath=*SPSettings().Widget;
    const FString Filename = FPackageName::LongPackageNameToFilename(PanelPackagePath, FPackageName::GetAssetPackageExtension());
    if (IFileManager::Get().FileExists(*Filename))
    {
        UE_LOG(LogTemp, Error, TEXT("SPForge: The generated widget already exists at %s"), *Filename);
        return nullptr;
    }

    UPackage* Package = CreatePackage(PanelPackagePath);
    if (FindObject<UObject>(Package, *PanelAssetName.ToString()))
    {
        UE_LOG(LogTemp, Error, TEXT("SPForge: %s is already loaded"), PanelPackagePath);
        return nullptr;
    }

    UWidgetBlueprint* Blueprint = CastChecked<UWidgetBlueprint>(FKismetEditorUtilities::CreateBlueprint(
        UUserWidget::StaticClass(), Package, PanelAssetName, BPTYPE_Normal, UWidgetBlueprint::StaticClass(),
        UWidgetBlueprintGeneratedClass::StaticClass(), TEXT("SPForge")));
    UEdGraph* Graph = FBlueprintEditorUtils::FindEventGraph(Blueprint);
    if (!Graph || !Blueprint->WidgetTree)
    {
        UE_LOG(LogTemp, Error, TEXT("SPForge: Widget tree or event graph is missing for %s"), PanelPackagePath);
        return nullptr;
    }

    // Clear any unconnected events the editor created from its project defaults.
    const TArray<TObjectPtr<UEdGraphNode>> DefaultNodes = Graph->Nodes;
    for (UEdGraphNode* Node : DefaultNodes)
    {
        Graph->RemoveNode(Node);
    }
    if(Silent){
        // Keep Slate ticks, but never provide a drawable or interactive child.
        UCanvasPanel* Root=Blueprint->WidgetTree->ConstructWidget<UCanvasPanel>(UCanvasPanel::StaticClass(),TEXT("SPMotionRoot"));
        Root->SetVisibility(ESlateVisibility::HitTestInvisible);
        Blueprint->WidgetTree->RootWidget=Root;
        if(!CompilePanel(*Blueprint))return nullptr;
        SPAddMotionLogic(Blueprint);
    }else{
        BuildWidgetTree(*Blueprint->WidgetTree);

        FEdGraphPinType BooleanType;
        BooleanType.PinCategory = UEdGraphSchema_K2::PC_Boolean;
        FEdGraphPinType NumberType;NumberType.PinCategory=UEdGraphSchema_K2::PC_Int;
        FEdGraphPinType FloatType;FloatType.PinCategory=UEdGraphSchema_K2::PC_Real;FloatType.PinSubCategory=UEdGraphSchema_K2::PC_Double;
        for(const auto& C:SPSettings().Controls)
            if(!FBlueprintEditorUtils::AddMemberVariable(Blueprint,C.Request,BooleanType,TEXT("false"))||
               !FBlueprintEditorUtils::AddMemberVariable(Blueprint,C.Hidden,C.Indexed()?NumberType:BooleanType,C.Indexed()?TEXT("0"):TEXT("false")))return nullptr;
        for(const auto& M:SPSettings().MorphControls)
            if(!FBlueprintEditorUtils::AddMemberVariable(Blueprint,M.ValueState,FloatType,*FString::SanitizeFloat(M.Default))||
               !FBlueprintEditorUtils::AddMemberVariable(Blueprint,M.SpeedState,FloatType,*FString::SanitizeFloat(M.Speed))||
               !FBlueprintEditorUtils::AddMemberVariable(Blueprint,M.PlayingState,BooleanType,M.Playing?TEXT("true"):TEXT("false")))return nullptr;
        if(!FBlueprintEditorUtils::AddMemberVariable(Blueprint,TEXT("bIsMovingPanel"),BooleanType,TEXT("false")) ||
           !FBlueprintEditorUtils::AddMemberVariable(Blueprint,CloseRequestName,BooleanType,TEXT("false")) || !CompilePanel(*Blueprint))return nullptr;
        int32 RowY=0;
        for(const auto& C:SPSettings().Controls){
            if(!AddClickRequest(*Blueprint,*Graph,C.Button,C.Request,RowY))return nullptr;
            RowY+=180;
        }
        if(!AddClickRequest(*Blueprint,*Graph,CloseButtonName,CloseRequestName,-180.f) ||
           !AddClickRequest(*Blueprint,*Graph,TEXT("SPDragBar"),TEXT("bIsMovingPanel"),-360.f,TEXT("OnPressed")) ||
           !AddClickRequest(*Blueprint,*Graph,TEXT("SPDragBar"),TEXT("bIsMovingPanel"),-540.f,TEXT("OnReleased"),false))return nullptr;
        const int32 Pages=SPSettings().Pages();
        if(Pages>1)for(int32 Page=0;Page<Pages;++Page){
            for(bool Next:{false,true}){
                const int32 Destination=(Page+(Next?1:Pages-1))%Pages;
                if(!AddPageChange(*Blueprint,*Graph,SPSettings().PageKey(Next,Page),Destination,RowY))return nullptr;
                RowY+=225;
            }
        }
        SPAddPanelLogic(Blueprint);
        for(int32 I=0;I<SPSettings().MorphControls.Num();++I){
            const auto& M=SPSettings().MorphControls[I];
            if(M.Mode!=TEXT("FOLLOW")&&
                (!AddClickRequest(*Blueprint,*Graph,M.Track(),M.Holding(),1800.f+I*240.f,TEXT("OnPressed"),true,M.Sample()) ||
                 !AddClickRequest(*Blueprint,*Graph,M.Track(),M.Holding(),1880.f+I*240.f,TEXT("OnReleased"),false)))return nullptr;
            if(M.Mode==TEXT("ANIMATED")&&!AddMorphPlayEvent(*Blueprint,*Graph,M,1850.f+I*180.f))return nullptr;
        }
    }
    if (!CompilePanel(*Blueprint) ||
        !Blueprint->GeneratedClass->IsFunctionImplementedInScript(GET_FUNCTION_NAME_CHECKED(UUserWidget, Tick)) ||
        Blueprint->GeneratedClass->GetDefaultObject<UUserWidget>()->GetDesiredTickFrequency() != EWidgetTickFrequency::Auto)
    {
        UE_LOG(LogTemp, Error, TEXT("SPForge: Could not compile the widget and its tick event for %s"), PanelPackagePath);
        return nullptr;
    }

    FSavePackageArgs SaveArgs;
    SaveArgs.TopLevelFlags = RF_Public | RF_Standalone;
    Blueprint->MarkPackageDirty();
    if (!IFileManager::Get().MakeDirectory(*FPaths::GetPath(Filename), true) ||
        !UPackage::SavePackage(Package, Blueprint, *Filename, SaveArgs))
    {
        UE_LOG(LogTemp, Error, TEXT("SPForge: Could not save %s"), *Filename);
        return nullptr;
    }
    FAssetRegistryModule::AssetCreated(Blueprint);
    return Blueprint->GeneratedClass;
}

