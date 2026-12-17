#include "SPSettings.h"
#include "Components/ScrollBox.h"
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
#include "Components/HorizontalBox.h"
#include "Components/HorizontalBoxSlot.h"
#include "Components/SizeBox.h"
#include "Components/TextBlock.h"
#include "Components/VerticalBox.h"
#include "Components/VerticalBoxSlot.h"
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

namespace
{
const FName PanelAssetName(TEXT("WBP_Cloak"));
const FName CloseButtonName(TEXT("ClosePanel"));
const FName CloseRequestName(TEXT("bCloseRequested"));

const FLinearColor Ivory = FLinearColor::FromSRGBColor(FColor(248, 244, 233));
const FLinearColor Muted = FLinearColor::FromSRGBColor(FColor(163, 184, 202));
const FLinearColor Mint = FLinearColor::FromSRGBColor(FColor(142, 228, 219));
const FLinearColor Frame = FLinearColor::FromSRGBColor(FColor(61, 81, 102));
const FLinearColor PanelFill = FLinearColor::FromSRGBColor(FColor(18, 24, 37, 248));
const FLinearColor ControlFill = FLinearColor::FromSRGBColor(FColor(32, 43, 62));
const FLinearColor ControlHover = FLinearColor::FromSRGBColor(FColor(47, 70, 94));
const FLinearColor ControlPressed = FLinearColor::FromSRGBColor(FColor(29, 53, 80));
const FLinearColor BadgeFill = FLinearColor::FromSRGBColor(FColor(26, 59, 68));

UTextBlock* MakeText(UWidgetTree& Tree, FName Name, const TCHAR* Text, float Size,
    const FLinearColor& Color, FName Typeface, int32 LetterSpacing = 0)
{
    UTextBlock* Label = Tree.ConstructWidget<UTextBlock>(UTextBlock::StaticClass(), Name);
    FSlateFontInfo Font = Label->GetFont();
    Font.Size = Size;
    Font.TypefaceFontName = Typeface;
    Font.LetterSpacing = LetterSpacing;
    Label->SetFont(Font);
    Label->SetText(FText::AsCultureInvariant(FString(Text)));
    Label->SetColorAndOpacity(FSlateColor(Color));
    Label->SetVisibility(ESlateVisibility::HitTestInvisible);
    return Label;
}

UButton* MakeButton(UWidgetTree& Tree, FName Name, const FLinearColor& Normal)
{
    UButton* Button = Tree.ConstructWidget<UButton>(UButton::StaticClass(), Name);
    FButtonStyle Style;
    Style.SetNormal(FSlateRoundedBoxBrush(Normal, 7.0f, Frame, 1.0f));
    Style.SetHovered(FSlateRoundedBoxBrush(ControlHover, 7.0f, Mint, 1.0f));
    Style.SetPressed(FSlateRoundedBoxBrush(ControlPressed, 7.0f, Frame, 1.0f));
    Style.SetDisabled(FSlateRoundedBoxBrush(Normal, 7.0f, Frame, 1.0f));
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
    Panel->SetContent(PanelWidth);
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
    UButton* CloseButton = MakeButton(Tree, CloseButtonName, PanelFill);
    CloseSize->SetContent(CloseButton);
    UButtonSlot* CloseSlot = CastChecked<UButtonSlot>(CloseButton->SetContent(
        MakeText(Tree, TEXT("CloseLabel"), TEXT("X"), 12.0f, Ivory, Bold)));
    CloseSlot->SetPadding(FMargin(0.0f));
    CloseSlot->SetHorizontalAlignment(HAlign_Center);
    CloseSlot->SetVerticalAlignment(VAlign_Center);

    USizeBox* ListSize=Tree.ConstructWidget<USizeBox>(USizeBox::StaticClass(),TEXT("ListSize"));
    ListSize->SetMaxDesiredHeight(330.f);
    Layout->AddChildToVerticalBox(ListSize);
    UScrollBox* List=Tree.ConstructWidget<UScrollBox>(UScrollBox::StaticClass(),TEXT("PartList"));
    ListSize->SetContent(List); List->SetScrollBarVisibility(ESlateVisibility::Collapsed);
    UHorizontalBox* Row=nullptr;
    const auto& Controls=SPSettings().Controls;
    for(int32 I=0;I<Controls.Num();++I){
        const auto& C=Controls[I];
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
        Badge->SetBrush(FSlateRoundedBoxBrush(BadgeFill,6.f,Frame,1.f));Badge->SetPadding(FMargin(8,4));
        Badge->SetVisibility(ESlateVisibility::HitTestInvisible);
        auto* StatusLabel=MakeText(Tree,C.Status,C.Indexed()?*C.Badge(0):TEXT("ON"),11.f,C.Indexed()?FLinearColor::FromSRGBColor(FColor(255,202,137)):Mint,Bold,45);StatusLabel->bIsVariable=true;
        Badge->SetContent(StatusLabel);Line->AddChildToHorizontalBox(Badge)->SetVerticalAlignment(VAlign_Center);
    }
    auto* Stats=MakeText(Tree,TEXT("SPMetrics"),TEXT(""),11.f,Mint,Regular,45);
    Stats->bIsVariable=true;
    Layout->AddChildToVerticalBox(Stats)->SetPadding(FMargin(2,11,0,0));
    const FString Footer=FString::Printf(TEXT("%02d   CONTROLS                                   %s    CLOSE"),Controls.Num(),*SPSettings().PanelKey);
    Layout->AddChildToVerticalBox(MakeText(Tree,TEXT("PanelFooter"),*Footer,10.f,Muted,Regular,70))->SetPadding(FMargin(2,13,0,0));

}

bool AddClickRequest(UWidgetBlueprint& Blueprint, UEdGraph& Graph, FName ButtonName, FName RequestName, float Y, FName Signal=TEXT("OnClicked"), bool ValueOn=true)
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
    return Value->DefaultValue == (ValueOn?TEXT("true"):TEXT("false"));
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
    BuildWidgetTree(*Blueprint->WidgetTree);

    FEdGraphPinType BooleanType;
    BooleanType.PinCategory = UEdGraphSchema_K2::PC_Boolean;
    FEdGraphPinType NumberType;NumberType.PinCategory=UEdGraphSchema_K2::PC_Int;
    for(const auto& C:SPSettings().Controls)
        if(!FBlueprintEditorUtils::AddMemberVariable(Blueprint,C.Request,BooleanType,TEXT("false"))||
           !FBlueprintEditorUtils::AddMemberVariable(Blueprint,C.Hidden,C.Indexed()?NumberType:BooleanType,C.Indexed()?TEXT("0"):TEXT("false")))return nullptr;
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
    SPAddPanelLogic(Blueprint);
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

